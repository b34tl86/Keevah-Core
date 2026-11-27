import dataclasses
from datetime import datetime

import pytest
from sqlalchemy import event

from backend.models import Disposition, MemberRole
from backend.models import types as model_types
from backend.permissions import Cap
from backend.schemas.report_builder import CustomDefinition
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services import caller_data, caller_numbers
from backend.services.reports import call_detail, custom, fields
from backend.services.reports.custom import (
    CallerGroupRefused,
    CallerNumbersNotReady,
    NoVisibleColumns,
    build_custom,
    custom_row_cap,
    stream_custom,
)
from backend.services.reports.fields import FIELDS
from backend.services.reports.refusals import CustomRefused
from tests.conftest import make_member
from tests.report_helpers import context, freeze, report_call, scope_for


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    freeze(monkeypatch)
    monkeypatch.setattr(caller_numbers, "ready", lambda db: True)


@pytest.fixture
def five(db, tenant):  # newest is 14:00; the 10:00 call has no department
    return [report_call(db, tenant, started_at=datetime(2026, 11, 20, 10 + i), duration_seconds=d,
                        caller_id="+971505550111", department="billing" if i else None,
                        ai_summary=f"Summary {i}", action_items=["Ring back"])
            for i, d in enumerate((50, 10, 40, 20, 30))]


def definition(cols, **kw):
    return CustomDefinition(columns=[c if isinstance(c, dict) else {"field": c} for c in cols], **kw)


def run(db, scope, cols, ctx=None, page=1, page_size=50, **kw):
    filters = kw.pop("filters", {})
    return build_custom(db, scope, ReportRequest(filters=ReportFilters(**filters), definition=definition(cols, **kw),
                                                 page=page, page_size=page_size), ctx or context())


def test_builder_runs_in_viewer_scope(db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    report_call(db, tenant, department="support", caller_name="Mine")
    report_call(db, tenant, department="billing", caller_name="Theirs")
    r = run(db, scope_for(db, lead, tenant), ["caller_name"], filters={"departments": ["billing"]},
            ctx=context(departments=("support",)))
    assert [row["caller_name"] for row in r.tables[0].rows] == ["Mine"]  # billing in the filter can't widen it
    assert "Theirs" not in r.model_dump_json() and "illing" not in " ".join(r.chips)


def test_builder_needs_a_definition(db, owner, tenant):
    with pytest.raises(CustomRefused, match="Choose the report's columns."):
        build_custom(db, scope_for(db, owner, tenant), ReportRequest(), context())


def test_builder_drops_summary_without_calls_view(db, owner, tenant, five, monkeypatch):
    seen = []
    monkeypatch.setattr(model_types, "decrypt_value", lambda t: seen.append(t) or "")
    scope = dataclasses.replace(scope_for(db, owner, tenant), caps=frozenset({Cap.REPORTS_VIEW}))
    r = run(db, scope, ["started_at", {"field": "ai_summary", "label": "Notes"}])
    assert [c.key for c in r.tables[0].columns] == ["started_at"] and seen == []
    assert r.download_limit is None  # nothing encrypted left in this viewer's output (F10)
    assert custom_row_cap(definition(["started_at", "ai_summary"]), scope) is None
    with pytest.raises(NoVisibleColumns, match="None of this report's columns are open to you."):
        run(db, scope, ["ai_summary", "action_items"])  # a domain exception: the worker and dispatcher catch it


def test_builder_decrypts_only_scoped_calls(db, tenant, monkeypatch):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    for i in range(2):
        report_call(db, tenant, department="support", ai_summary=f"Mine {i}")
    report_call(db, tenant, department="billing", ai_summary="Theirs")
    decrypted, reads = [], []
    real = model_types.decrypt_value
    monkeypatch.setattr(model_types, "decrypt_value", lambda t: decrypted.append(t) or real(t))
    listen = lambda conn, cur, s, *a: "ai_summary" in s and reads.append(s)
    event.listen(db.get_bind(), "before_cursor_execute", listen)
    try:
        r = run(db, scope_for(db, lead, tenant), ["started_at", "ai_summary"], ctx=context(departments=("support",)))
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", listen)
    assert sorted(row["ai_summary"] for row in r.tables[0].rows) == ["Mine 0", "Mine 1"]
    assert reads and all("call_logs.tenant_id =" in s and ("json_each" in s or "call_logs.department IN" in s)
                         for s in reads)  # the department clause, never by id alone
    assert "Theirs" not in [real(t) for t in decrypted]  # no out-of-scope summary is ever decrypted


def test_summaries_are_read_through_call_detail(db, owner, tenant, five, monkeypatch):
    asked = []
    real = call_detail.summaries
    monkeypatch.setattr(call_detail, "summaries", lambda db, scope, ids: asked.append(ids) or real(db, scope, ids))
    r = run(db, scope_for(db, owner, tenant), ["started_at", "action_items"], page_size=2)
    assert [row["action_items"] for row in r.tables[0].rows] == ["Ring back", "Ring back"]
    assert [len(ids) for ids in asked] == [2]  # the page's ids only


def test_other_departments_calls_hide_person_and_extension(db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    report_call(db, tenant, department="billing", put_through_to="Omar Haddad", transferred_to_extension="2417",
                transfer_attempts=[{"department": "support", "style": "warm", "outcome": "declined",
                                    "notes_due": False}])
    report_call(db, tenant, department="support", put_through_to="Omar Haddad", transferred_to_extension="1100")
    ctx = context(departments=("support",), people_departments={"Omar Haddad": "support"})
    scope = scope_for(db, lead, tenant)
    cols = ["started_at", "put_through_to", "transferred_to_extension"]
    for kw in ({}, {"group_by": "person"}, {"group_by": "person", "layout": "summary"},
               {"group_by": "department", "layout": "chart_and_table"}):
        for sort in (None, "put_through_to", "transferred_to_extension"):
            for desc in (True, False):
                r = run(db, scope, cols, ctx=ctx, sort=sort, desc=desc, **kw)
                assert "2417" not in r.model_dump_json(), (kw, sort, desc)
                if kw.get("layout", "table") == "table":
                    rows = r.tables[0].rows
                    assert sum(row["put_through_to"] == "Omar Haddad" for row in rows) == 1
                    assert {row["put_through_to"] for row in rows} == {"Omar Haddad", "Other departments"}
    by_ext = run(db, scope, cols, ctx=ctx, sort="transferred_to_extension", desc=False).tables[0].rows
    assert [row["transferred_to_extension"] for row in by_ext] == [None, "1100"]  # sorted on the nulled value


def test_limited_sort_on_department_or_person_falls_back(db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    for person, hour in (("Ana Diaz", 9), ("Zed Park", 10), ("Bo Lin", 11)):
        report_call(db, tenant, department="support", put_through_to=person, started_at=datetime(2026, 11, 20, hour))
    t = run(db, scope_for(db, lead, tenant), ["started_at", "department", "put_through_to"], sort="put_through_to",
            desc=False, ctx=context(departments=("support",))).tables[0]
    assert [row["put_through_to"] for row in t.rows] == ["Bo Lin", "Zed Park", "Ana Diaz"]  # newest first (F7)
    sortable = {c.key: c.sortable for c in t.columns}
    assert (sortable["department"], sortable["put_through_to"], sortable["started_at"]) == (False, False, True)


def test_masked_sort_falls_back_to_newest_first(db, owner, tenant):
    for number, hour in (("+15550000009", 9), ("+15550000001", 10)):
        report_call(db, tenant, caller_id=number, started_at=datetime(2026, 11, 20, hour))
    t = run(db, scope_for(db, owner, tenant), ["caller_id", "callback_number", "caller_name", "started_at"],
            sort="caller_id", desc=False, filters={"mask_numbers": True}).tables[0]
    assert [row["started_at"].hour for row in t.rows] == [10, 9]  # newest first, not by number; not a 422
    sortable = {c.key: c.sortable for c in t.columns}
    assert (sortable["caller_id"], sortable["callback_number"], sortable["caller_name"]) == (False, False, False)
    t = run(db, scope_for(db, owner, tenant), ["caller_id", "started_at"], sort="caller_id", desc=False).tables[0]
    assert [row["caller_id"] for row in t.rows] == ["+15550000001", "+15550000009"]  # unmasked: by number


def test_caller_group_needs_calls_view_and_one_org(db, owner, tenant, super_admin):
    report_call(db, tenant, caller_e164="+15550000001")
    narrow = dataclasses.replace(scope_for(db, owner, tenant), caps=frozenset({Cap.REPORTS_VIEW}))
    with pytest.raises(CallerGroupRefused, match="Grouping by caller needs access to call logs."):
        run(db, narrow, ["started_at"], group_by="caller", layout="summary")
    with pytest.raises(CallerGroupRefused):
        run(db, scope_for(db, super_admin), ["started_at"], group_by="caller", layout="summary")  # all organisations
    assert run(db, scope_for(db, owner, tenant), ["started_at"], group_by="caller", layout="summary").tables


def test_caller_group_waits_for_caller_numbers(db, owner, tenant, monkeypatch):
    monkeypatch.setattr(caller_numbers, "ready", lambda db: False)
    with pytest.raises(CallerNumbersNotReady):
        run(db, scope_for(db, owner, tenant), ["started_at"], group_by="caller")


def test_refusal_is_looked_up_through_the_module(db, owner, tenant, monkeypatch):
    monkeypatch.setattr(custom, "refusal", lambda scope, d: NoVisibleColumns("patched"))
    with pytest.raises(NoVisibleColumns, match="patched"):
        run(db, scope_for(db, owner, tenant), ["started_at"])


def test_builder_masks_all_number_fields(db, owner, tenant):
    report_call(db, tenant, caller_id="+971505550101", callback_number="+971505550222",
                caller_e164="+971505550101", caller_name="+971505550333", caller_company="Acme")
    r = run(db, scope_for(db, owner, tenant), ["caller_id", "callback_number", "caller_name", "caller_company",
                                               "started_at"], filters={"mask_numbers": True}, group_by="caller")
    dumped = r.model_dump_json()
    assert "5550101" not in dumped and "5550222" not in dumped and "5550333" not in dumped
    row = r.tables[0].rows[0]
    assert (row["caller_id"], row["callback_number"], row["caller_name"], row["caller_company"]) == (
        "•••101", "•••222", None, "Acme")  # a name with digits is blanked (F9)
    assert r.tables[0].groups[0].label == "•••101"
    assert {f.key for f in FIELDS.values() if f.maskable} == {"caller_id", "callback_number", "caller_name",
                                                              "caller_company"}


def test_opted_out_callers_show_no_name_or_summary(db, owner, tenant, monkeypatch):
    report_call(db, tenant, caller_e164="+971505550101", caller_name="Hidden", caller_company="Hidden Co",
                reference_number="R1", ai_summary="Hidden summary", action_items=["Hidden item"])
    report_call(db, tenant, caller_e164="+971505550202", caller_name="Shown", ai_summary="Shown summary",
                started_at=datetime(2026, 11, 20, 9))
    monkeypatch.setattr(caller_data, "opted_out_numbers",
                        lambda db, tenant_id, numbers: {"+971505550101"} & set(numbers))
    asked = []
    real = call_detail.summaries
    monkeypatch.setattr(call_detail, "summaries", lambda db, scope, ids: asked.extend(ids) or real(db, scope, ids))
    r = run(db, scope_for(db, owner, tenant), ["started_at", "caller_name", "caller_company", "reference_number",
                                               "ai_summary", "action_items"])
    assert [(row["caller_name"], row["caller_company"], row["reference_number"], row["ai_summary"],
             row["action_items"]) for row in r.tables[0].rows] == [
        (None, None, None, None, None), ("Shown", "Globex", "INV-1001", "Shown summary", None)]
    assert len(asked) == 1  # the opted-out caller's summary is never read
    assert "Hidden" not in r.model_dump_json()


def test_table_layout_groups_carry_across_pages(db, owner, tenant):
    for dep, n in (("billing", 3), ("support", 2)):
        for _ in range(n):
            report_call(db, tenant, department=dep, duration_seconds=10)
    scope = scope_for(db, owner, tenant)
    t = run(db, scope, ["started_at", "duration_seconds"], group_by="department", page=1, page_size=2).tables[0]
    assert [(g.label, g.start, g.count, g.continued, g.subtotal) for g in t.groups] == [
        ("Billing", 0, 2, False, None)]
    t = run(db, scope, ["started_at", "duration_seconds"], group_by="department", page=2, page_size=2).tables[0]
    assert [(g.label, g.start, g.count, g.continued) for g in t.groups] == [("Billing", 0, 1, True),
                                                                            ("Support", 1, 1, False)]
    assert t.groups[0].subtotal == {"calls": 3, "duration_seconds": 30, "started_at": "Subtotal: 3 calls"}
    assert t.groups[1].subtotal is None and t.total["started_at"] == "Total: 5 calls"
    assert t.total_rows == 5
    t = run(db, scope, ["started_at", "duration_seconds"], group_by="department", page=3, page_size=2).tables[0]
    assert [(g.label, g.start, g.count, g.continued) for g in t.groups] == [("Support", 0, 1, True)]
    assert t.groups[0].subtotal == {"calls": 2, "duration_seconds": 20, "started_at": "Subtotal: 2 calls"}


def test_subtotal_words_and_yes_counts(db, owner, tenant):
    report_call(db, tenant, department="billing", flagged=True)
    report_call(db, tenant, department="billing", flagged=False)
    t = run(db, scope_for(db, owner, tenant), ["flagged", "department"], group_by="department").tables[0]
    assert t.groups[0].subtotal == {"calls": 2, "flagged": 1, "department": "Subtotal: 2 calls"}
    t = run(db, scope_for(db, owner, tenant), ["flagged"], group_by="department",
            filters={"outcomes": ["completed"]}).tables[0]
    assert t.total == {"calls": 2, "flagged": 1}  # every column totalled: no words
    one = run(db, scope_for(db, owner, tenant), ["started_at"], filters={"flagged": True}).tables[0]
    assert one.total == {"calls": 1, "started_at": "Total: 1 call"} and one.groups == []


def test_summary_and_chart_layouts(db, owner, tenant):
    for d in ("billing", "billing", "support"):
        report_call(db, tenant, department=d, duration_seconds=60)
    scope = scope_for(db, owner, tenant)
    r = run(db, scope, [{"field": "duration_seconds", "label": "Talk time"}, "caller_name", "flagged"],
            group_by="department", layout="chart_and_table")
    t = r.tables[0]
    assert (t.key, t.title, t.groups) == ("summary", "Summary", [])
    assert [c.label for c in t.columns] == ["Department", "Calls", "Talk time", "Asked for instructions"]
    assert [c.kind for c in t.columns] == ["text", "int", "duration", "int"]  # a Yes count is a number
    assert [(row["group"], row["calls"], row["duration_seconds"]) for row in t.rows] == [
        ("Billing", 2, 120), ("Support", 1, 60)]
    assert t.total == {"group": "Total: 3 calls", "calls": 3, "duration_seconds": 180, "flagged": 0}
    assert r.bars.title == "Calls by department" and [b.total for b in r.bars.rows] == [2, 1]
    assert [s.key for s in r.bars.series] == ["calls"] and r.line is None
    assert r.cards == [] and r.subtitle == "Calls by department" and r.download_limit is None
    r = run(db, scope, ["started_at"], group_by="day", layout="chart_and_table", chart="line")
    assert len(r.line.points) == 7 and sum(p.value for p in r.line.points) == 3  # empty days kept as 0
    assert r.line.title == "Calls by day" and r.bars is None
    r = run(db, scope, ["started_at", "ai_summary"], group_by="department", layout="summary")
    assert r.bars is None and r.line is None and r.download_limit is None  # a summary shows nothing encrypted
    assert run(db, scope, ["started_at"]).subtitle == "Every call, one row each"


def test_bar_chart_stops_at_30_groups(db, owner, tenant):
    for i in range(31):
        report_call(db, tenant, caller_e164=f"+1555000{i:04}")
    r = run(db, scope_for(db, owner, tenant), ["started_at"], group_by="caller", layout="chart_and_table")
    assert len(r.bars.rows) == 30 and r.bars.title == "Calls by caller, first 30"
    assert len(r.tables[0].rows) == 31


def test_encrypted_columns_cap_downloads_at_5000(db, owner, tenant, five, monkeypatch):
    monkeypatch.setattr(fields, "ENCRYPTED_ROW_LIMIT", 3)
    scope = scope_for(db, owner, tenant)
    r = run(db, scope, ["started_at", "ai_summary"], ctx=context(for_export=True))
    assert (len(r.tables[0].rows), r.tables[0].total_rows, r.truncated, r.download_limit) == (3, 5, True, 3)
    assert custom_row_cap(definition(["started_at"]), scope) is None
    assert custom_row_cap(definition(["ai_summary"], group_by="day", layout="summary"), scope) is None
    streamed = context(for_export=True, streamed=True)
    req = ReportRequest(definition=definition(["started_at", "ai_summary"]))
    head = build_custom(db, scope, req, streamed)
    assert head.tables[0].rows == [] and head.tables[0].groups == [] and head.truncated
    assert head.download_limit == 3 and head.tables[0].total_rows == 5
    lines = [x for chunk in stream_custom(db, scope, req, streamed) for x in chunk]
    assert [kind for kind, _ in lines] == ["row"] * 3  # the stream stops at the same cap
    assert [row["ai_summary"] for _, row in lines] == ["Summary 4", "Summary 3", "Summary 2"]


def test_stream_carries_group_headings_and_subtotals(db, owner, tenant, monkeypatch):
    monkeypatch.setattr(call_detail, "CHUNK", 2)
    for dep, n in (("billing", 3), ("support", 2)):
        for _ in range(n):
            report_call(db, tenant, department=dep, duration_seconds=10)
    req = ReportRequest(definition=definition(["started_at", "duration_seconds"], group_by="department"))
    chunks = list(stream_custom(db, scope_for(db, owner, tenant), req, context(for_export=True, streamed=True)))
    kinds = [kind for chunk in chunks for kind, _ in chunk]
    assert kinds == ["heading", "row", "row", "row", "subtotal", "heading", "row", "row", "subtotal"]
    assert len(chunks) == 3  # 2 + 2 + 1 rows, each chunk its own read
    flat = [x for chunk in chunks for x in chunk]
    assert (flat[0], flat[5]) == (("heading", "Billing"), ("heading", "Support"))
    assert flat[4] == ("subtotal", {"calls": 3, "duration_seconds": 30, "started_at": "Subtotal: 3 calls"})


def test_stream_stopped_by_the_cap_leaves_the_open_group_without_a_subtotal(db, owner, tenant):
    for dep, n in (("billing", 3), ("support", 2)):
        for _ in range(n):
            report_call(db, tenant, department=dep)
    req = ReportRequest(definition=definition(["started_at"], group_by="department"))
    ctx = context(for_export=True, streamed=True, row_cap=4)
    kinds = [kind for chunk in stream_custom(db, scope_for(db, owner, tenant), req, ctx) for kind, _ in chunk]
    assert kinds == ["heading", "row", "row", "row", "subtotal", "heading", "row"]


def test_streamed_head_keeps_the_chart_and_the_stream_gives_the_summary(db, owner, tenant):
    for d in ("billing", "billing", "support"):
        report_call(db, tenant, department=d)
    scope = scope_for(db, owner, tenant)
    req = ReportRequest(definition=definition(["started_at"], group_by="department", layout="chart_and_table",
                                              orientation="portrait"))
    ctx = context(for_export=True, streamed=True)
    head = build_custom(db, scope, req, ctx)
    assert head.tables[0].rows == [] and head.bars.title == "Calls by department"  # F11
    assert head.page.orientation == "portrait" and head.formats is not None
    assert head.tables[0].total == {"group": "Total: 3 calls", "calls": 3}
    chunks = list(stream_custom(db, scope, req, ctx))
    assert chunks == [[("row", {"group": "Billing", "calls": 2}), ("row", {"group": "Support", "calls": 1})]]


def test_page_and_formats_travel_with_the_result(db, owner, tenant):
    r = run(db, scope_for(db, owner, tenant), ["started_at"], orientation="portrait", paper="letter",
            date_format="dd/mm/yyyy", duration_format="seconds")
    assert (r.page.orientation, r.page.paper, r.formats.date, r.formats.duration) == (
        "portrait", "letter", "dd/mm/yyyy", "seconds")
    assert (r.key, r.title) == ("custom", "Custom report")


def test_cells_follow_the_reports_rules(db, owner, tenant):
    report_call(db, tenant, department=None, put_through_to=None, disposition=Disposition.voicemail,
                spam_reason="robocall", action_items=["One", "Two"])
    row = run(db, scope_for(db, owner, tenant), ["disposition", "department", "put_through_to", "spam",
                                                 "action_items"]).tables[0].rows[0]
    assert row == {"disposition": "Message taken", "department": "No department", "put_through_to": "No one by name",
                   "spam": True, "action_items": "One; Two"}


def well_formed(lines):
    """Every row inside a group: heading, its rows, then exactly one subtotal, before the next heading or the end."""
    state = "out"
    for kind, _ in lines:
        if kind == "heading":
            assert state == "out", lines
            state = "open"
        elif kind == "row":
            assert state in ("open", "rows"), lines
            state = "rows"
        else:
            assert state == "rows", lines
            state = "out"
    assert state == "out", lines


def stream_while_changing(db, owner, tenant, monkeypatch, change):
    """Billing calls at 12, 11, 10 and support at 14, 13; CHUNK=2; `change` runs between the first and second read."""
    monkeypatch.setattr(call_detail, "CHUNK", 2)
    calls = {}
    for dep, hours in (("billing", (10, 11, 12)), ("support", (13, 14))):
        for h in hours:
            calls[h] = report_call(db, tenant, department=dep, started_at=datetime(2026, 11, 20, h))
    req = ReportRequest(definition=definition(["started_at"], group_by="department"))
    stream = stream_custom(db, scope_for(db, owner, tenant), req, context(for_export=True, streamed=True))
    lines = list(next(stream))
    change(calls)
    lines += [x for chunk in stream for x in chunk]
    return lines


def test_a_call_added_mid_stream_repeats_no_row(db, owner, tenant, monkeypatch):
    def add(calls):
        report_call(db, tenant, department="billing", started_at=datetime(2026, 11, 20, 15))  # sorts first
    lines = stream_while_changing(db, owner, tenant, monkeypatch, add)
    hours = [row["started_at"].hour for kind, row in lines if kind == "row"]
    assert hours == [12, 11, 10, 14, 13]  # no repeat, the new call is behind the cursor
    well_formed(lines)
    assert [kind for kind, _ in lines].count("subtotal") == 2


def test_a_call_deleted_mid_stream_skips_no_row(db, owner, tenant, monkeypatch):
    def delete(calls):
        db.delete(calls[12])  # already read
        db.commit()
    lines = stream_while_changing(db, owner, tenant, monkeypatch, delete)
    hours = [row["started_at"].hour for kind, row in lines if kind == "row"]
    assert hours == [12, 11, 10, 14, 13]  # 10:00 not skipped
    well_formed(lines)
    assert [v for k, v in lines if k == "heading"] == ["Billing", "Support"]


def test_a_cap_at_a_group_end_still_closes_it(db, owner, tenant):
    for dep, n in (("billing", 3), ("support", 2)):
        for _ in range(n):
            report_call(db, tenant, department=dep)
    req = ReportRequest(definition=definition(["started_at"], group_by="department"))
    for cap, kinds in ((3, ["heading", "row", "row", "row", "subtotal"]),
                       (5, ["heading", "row", "row", "row", "subtotal", "heading", "row", "row", "subtotal"])):
        ctx = context(for_export=True, streamed=True, row_cap=cap)
        assert [k for chunk in stream_custom(db, scope_for(db, owner, tenant), req, ctx) for k, _ in chunk] == kinds


def test_stream_reads_render_the_group_case_once(db, owner, tenant, monkeypatch):
    monkeypatch.setattr(call_detail, "CHUNK", 2)
    for dep in ("billing", "billing", "support"):
        report_call(db, tenant, department=dep)
    req = ReportRequest(definition=definition(["started_at"], group_by="department"))
    scope = scope_for(db, owner, tenant)
    reads = []
    listen = lambda conn, cur, s, *a: "_sort" in s and reads.append(s)
    event.listen(db.get_bind(), "before_cursor_execute", listen)
    try:
        list(stream_custom(db, scope, req, context(for_export=True, streamed=True)))
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", listen)
    assert len(reads) == 2 and all(s.count("CASE") == 1 for s in reads)  # the keyset names the subquery's column
    assert "custom_group_key >" in reads[1]  # the second read starts after the first one's last call
