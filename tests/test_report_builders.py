import dataclasses
from datetime import date, datetime

import pytest
from sqlalchemy import event, func, select

from backend.models import CallLog, Disposition
from backend.models import types as model_types
from backend.permissions import Cap
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services.call_service import CallLogFilters, list_call_logs
from backend.services.reports import call_detail, exporters
from backend.services.reports.call_detail import SORTABLE, build_call_detail
from backend.services.reports.messages import build_messages_and_missed
from backend.services.reports.put_through import build_put_through
from backend.services.reports.registry import REPORTS
from tests.report_helpers import SUPPORT_DECLINED, context, freeze, report_call, scope_for

SAM_WARM = {"department": "billing", "person": "Sam Lee", "style": "warm", "outcome": "accepted", "notes_due": False}
SAM_COLD = {**SAM_WARM, "style": "cold", "outcome": "put_through"}
ANA_NO_ANSWER = {"department": "sales", "person": "Ana Diaz", "style": "cold", "outcome": "no_answer", "notes_due": False}
DIAL_OUT = {"department": None, "person": "Sara", "style": "cold", "notes_due": False, "dialled": "+971501234567"}
TAKEOVER = {"department": None, "style": "takeover", "outcome": "no_answer", "notes_due": False, "by": "Sam", "reason": "taken"}


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    freeze(monkeypatch)


def req(page=1, page_size=50, sort=None, desc=True, **filters):
    return ReportRequest(filters=ReportFilters(**filters), page=page, page_size=page_size, sort=sort, desc=desc)


@pytest.fixture
def messages(db, tenant):
    def at(hour, **kw):
        return report_call(db, tenant, started_at=datetime(2026, 11, 20, hour), **kw)
    return [at(10, disposition=Disposition.voicemail, department="billing", caller_id="+971505550101",
               callback_number="+971505550222", returned_at=datetime(2026, 11, 21, 9)),
            at(11, disposition=Disposition.voicemail), at(12, disposition=Disposition.voicemail),
            at(13, disposition=Disposition.abandoned), at(14, disposition=Disposition.abandoned),
            at(15, disposition=Disposition.completed), at(16, disposition=Disposition.completed),
            at(17, disposition=Disposition.transferred)]


@pytest.fixture
def pt_calls(db, tenant):
    t = Disposition.transferred
    report_call(db, tenant, disposition=t, transfer_warm=True, put_through_to="Sam Lee", department="billing",
                transfer_attempts=[SAM_WARM])
    report_call(db, tenant, disposition=t, put_through_to="Sam Lee", department="billing",
                transfer_attempts=[ANA_NO_ANSWER, SAM_COLD])
    report_call(db, tenant, disposition=t, transfer_attempts=[{**DIAL_OUT, "outcome": "no_answer"},
                                                             {**DIAL_OUT, "outcome": "put_through"}])
    report_call(db, tenant, disposition=Disposition.voicemail, transfer_attempts=[SUPPORT_DECLINED])
    report_call(db, tenant, disposition=Disposition.voicemail, transfer_attempts=[TAKEOVER])


@pytest.fixture
def five(db, tenant):  # newest is 14:00; the 10:00 call has no department
    return [report_call(db, tenant, started_at=datetime(2026, 11, 20, 10 + i), duration_seconds=d,
                        caller_id="+971505550111", department="billing" if i else None,
                        ai_summary=f"Summary {i}", action_items=["Ring back"])
            for i, d in enumerate((50, 10, 40, 20, 30))]


# --- messages and missed calls
def test_messages_are_messages_and_hang_ups_only(db, owner, tenant, messages):
    r = build_messages_and_missed(db, scope_for(db, owner, tenant), req(), context())
    t = r.tables[0]
    assert (t.total_rows, len(t.rows), r.truncated) == (5, 5, False)
    assert [(c.key, c.value) for c in r.cards] == [("messages", 3), ("not_returned", 2), ("abandoned", 2)]
    assert [row["started_at"].hour for row in t.rows] == [14, 13, 12, 11, 10]
    assert [row["outcome"] for row in t.rows] == ["Abandoned"] * 2 + ["Message taken"] * 3
    assert [row["returned"] for row in t.rows] == [None, None, False, False, True]
    assert (t.rows[-1]["returned_at"], t.rows[-1]["department"], t.rows[0]["department"]) == (
        datetime(2026, 11, 21, 9), "Billing", "No department")


def test_messages_outcome_filter_intersects(db, owner, tenant, messages):
    scope = scope_for(db, owner, tenant)
    assert build_messages_and_missed(db, scope, req(outcomes=["completed"]), context()).tables[0].total_rows == 0
    assert build_messages_and_missed(db, scope, req(outcomes=["voicemail", "completed"]), context()).tables[0].total_rows == 3


def test_messages_returned_filter(db, owner, tenant, messages):
    rows = build_messages_and_missed(db, scope_for(db, owner, tenant), req(returned="returned"), context()).tables[0].rows
    assert [row["returned_at"] for row in rows] == [datetime(2026, 11, 21, 9)]


def test_messages_mask_numbers(db, owner, tenant, messages):
    r = build_messages_and_missed(db, scope_for(db, owner, tenant), req(mask_numbers=True), context())
    assert (r.tables[0].rows[-1]["caller_id"], r.tables[0].rows[-1]["callback_number"]) == ("•••101", "•••222")
    assert "Caller numbers masked" in r.chips


def test_messages_paged(db, owner, tenant, messages):
    t = build_messages_and_missed(db, scope_for(db, owner, tenant), req(page=2, page_size=2), context()).tables[0]
    assert ([row["started_at"].hour for row in t.rows], t.total_rows, t.page, t.page_size) == ([12, 11], 5, 2, 2)


def test_messages_say_when_downloads_would_stop(db, owner, tenant, messages, monkeypatch):
    monkeypatch.setattr(exporters, "EXPORT_ROW_LIMIT", 4)
    scope = scope_for(db, owner, tenant)
    on_screen = build_messages_and_missed(db, scope, req(), context())
    assert (on_screen.truncated, len(on_screen.tables[0].rows)) == (True, 5)  # R7: said on screen too
    exported = build_messages_and_missed(db, scope, req(), context(for_export=True))
    assert (exported.truncated, len(exported.tables[0].rows)) == (True, 4)


# --- put through
def test_put_through_by_person_and_department_add_up(db, owner, tenant, pt_calls):
    r = build_put_through(db, scope_for(db, owner, tenant), req(), context())
    people, depts = r.tables

    def row(table, name):
        return next(x for x in table.rows if x["name"] == name)
    assert [x["name"] for x in people.rows] == ["Sam Lee", "No one by name", "Ana Diaz"]
    assert row(people, "Sam Lee") == {"name": "Sam Lee", "put_through": 2, "warm": 1, "cold": 1,
                                      "not_answered": 0, "declined": 0}
    assert row(people, "Ana Diaz")["not_answered"] == 1
    assert [x["name"] for x in depts.rows] == ["Billing", "Sales", "Support", "No department"]
    assert (row(depts, "Sales")["not_answered"], row(depts, "Support")["declined"]) == (1, 1)
    raw = db.scalar(select(func.count()).select_from(CallLog).where(CallLog.disposition == Disposition.transferred))
    assert people.total["put_through"] == depts.total["put_through"] == raw == 3
    assert depts.total["not_answered"] == 1  # the takeover and the dial-out tries don't count
    assert [(c.key, c.value) for c in r.cards] == [("put_through", 3), ("warm", 1), ("not_answered", 1), ("declined", 1)]
    assert r.cards[1].note == "33% of put through"
    assert [b.label for b in r.bars.rows] == ["Billing", "No department"]
    assert (people.page_size, depts.page_size, people.total_rows) == (3, 4, 3)
    # a try with no person (Support's decline) counts under "No one by name", so the two totals agree
    assert row(people, "No one by name")["declined"] == 1 and people.total == depts.total


def test_put_through_people_filter(db, owner, tenant, pt_calls):
    r = build_put_through(db, scope_for(db, owner, tenant), req(people=["Sam Lee"]), context())
    people = r.tables[0]
    assert ([x["name"] for x in people.rows], people.total["put_through"]) == (["Sam Lee"], 2)
    # a try counts under its own person: Ana's unanswered try on a call put through to Sam isn't Sam's
    assert [(c.key, c.value) for c in r.cards] == [("put_through", 2), ("warm", 1), ("not_answered", 0), ("declined", 0)]
    assert people.total == r.tables[1].total


def put_through_counts(r):
    return [(c.key, c.value) for c in r.cards], [row for table in r.tables for row in table.rows]


def test_put_through_people_filter_keeps_the_persons_own_unanswered_tries(db, owner, tenant, pt_calls):
    r = build_put_through(db, scope_for(db, owner, tenant), req(people=["Ana Diaz"]), context())
    ana = {"put_through": 0, "warm": 0, "cold": 0, "not_answered": 1, "declined": 0}
    assert put_through_counts(r) == (
        [("put_through", 0), ("warm", 0), ("not_answered", 1), ("declined", 0)],
        [{"name": "Ana Diaz", **ana}, {"name": "Sales", **ana}])
    assert r.tables[0].total == r.tables[1].total


def test_put_through_department_filter_keeps_the_departments_own_tries(db, owner, tenant, pt_calls):
    scope = scope_for(db, owner, tenant)
    declined = {"put_through": 0, "warm": 0, "cold": 0, "not_answered": 0, "declined": 1}
    r = build_put_through(db, scope, req(departments=["support"]), context())  # only a declined try, on a message
    assert put_through_counts(r) == (
        [("put_through", 0), ("warm", 0), ("not_answered", 0), ("declined", 1)],
        [{"name": "No one by name", **declined}, {"name": "Support", **declined}])
    sales = build_put_through(db, scope, req(departments=["sales"]), context())  # Ana's try on a call about billing
    assert [(row["name"], row["not_answered"]) for row in sales.tables[1].rows] == [("Sales", 1)]
    billing = build_put_through(db, scope, req(departments=["billing"]), context())
    assert [(row["name"], row["put_through"], row["not_answered"]) for row in billing.tables[1].rows] == [
        ("Billing", 2, 0)]  # no Sales row: Ana's try was Sales'
    assert billing.tables[0].total == billing.tables[1].total
    nobody = build_put_through(db, scope, req(departments=["none"]), context())  # the dial-out call
    assert [(row["name"], row["put_through"]) for row in nobody.tables[1].rows] == [("No department", 1)]


def test_put_through_for_a_limited_member_with_a_department_filter(db, staff_limited, tenant):
    billing_try = {"department": "billing", "style": "cold", "outcome": "no_answer", "notes_due": False}
    report_call(db, tenant, disposition=Disposition.transferred, department="billing",
                transfer_attempts=[SUPPORT_DECLINED, billing_try])
    report_call(db, tenant, disposition=Disposition.transferred, department="billing",
                transfer_attempts=[billing_try, {**SAM_COLD}])  # never offered to support: not in their view
    report_call(db, tenant, disposition=Disposition.transferred, department="support",
                transfer_attempts=[{**SUPPORT_DECLINED, "outcome": "put_through"}])
    r = build_put_through(db, scope_for(db, staff_limited, tenant), req(departments=["support"]),
                          context(departments=("support",)))
    assert [(row["name"], row["put_through"], row["not_answered"], row["declined"]) for row in r.tables[1].rows] == [
        ("Support", 1, 0, 1)]
    assert [(c.key, c.value) for c in r.cards] == [("put_through", 1), ("warm", 0), ("not_answered", 0), ("declined", 1)]
    assert "illing" not in r.model_dump_json()
    everything = build_put_through(db, scope_for(db, staff_limited, tenant), req(), context(departments=("support",)))
    assert [row["name"] for row in everything.tables[1].rows] == ["Support", "Other departments"]
    assert everything.tables[1].total["put_through"] == 2  # the call never offered to support stays out of view


def test_put_through_never_names_another_department_to_a_limited_member(db, staff_limited, tenant):
    billing_try = {"department": "billing", "style": "cold", "outcome": "no_answer", "notes_due": False}
    report_call(db, tenant, disposition=Disposition.transferred, department="billing",
                transfer_attempts=[SUPPORT_DECLINED, billing_try])
    r = build_put_through(db, scope_for(db, staff_limited, tenant), req(), context(departments=("support",)))
    depts = r.tables[1]
    assert [x["name"] for x in depts.rows] == ["Support", "Other departments"]
    assert depts.rows[1] == {"name": "Other departments", "put_through": 1, "warm": 0, "cold": 1,
                             "not_answered": 1, "declined": 0}
    assert depts.total["name"] == "Total" and [b.label for b in r.bars.rows] == ["Other departments"]
    assert "illing" not in r.model_dump_json()  # neither "Billing" nor "billing", anywhere


def test_put_through_limited_hides_other_department_people(db, owner, staff_limited, tenant):
    omar = {**SUPPORT_DECLINED, "person": "Omar Haddad", "outcome": "put_through"}
    report_call(db, tenant, disposition=Disposition.transferred, department="billing", put_through_to="Sam Lee",
                transfer_attempts=[SUPPORT_DECLINED, ANA_NO_ANSWER, SAM_COLD])  # in view: offered to support
    report_call(db, tenant, disposition=Disposition.transferred, department="support",
                put_through_to="Omar Haddad", transfer_attempts=[omar])
    r = build_put_through(db, scope_for(db, staff_limited, tenant), req(), context(departments=("support",)))
    people, depts = r.tables
    assert [row["name"] for row in people.rows] == ["Omar Haddad", "No one by name", "Other departments"]
    assert people.rows[-1] == {"name": "Other departments", "put_through": 1, "warm": 0, "cold": 1,
                               "not_answered": 1, "declined": 0}  # Sam's call and Ana's try
    assert people.total == depts.total
    assert "Sam" not in r.model_dump_json() and "Ana" not in r.model_dump_json()
    everyone = build_put_through(db, scope_for(db, owner, tenant), req(), context()).tables[0]
    assert {"Sam Lee", "Ana Diaz", "Omar Haddad"} <= {row["name"] for row in everyone.rows}


# --- call detail
def test_call_detail_pages_and_decrypts_only_the_page(db, owner, tenant, five, monkeypatch):
    seen, real = [], model_types.decrypt_value
    monkeypatch.setattr(model_types, "decrypt_value", lambda t: seen.append(t) or real(t))
    t = build_call_detail(db, scope_for(db, owner, tenant), req(page=2, page_size=2), context()).tables[0]
    assert (t.total_rows, t.page, t.page_size, len(t.rows)) == (5, 2, 2, 2)
    assert [row["started_at"].hour for row in t.rows] == [12, 11]  # newest first by default
    assert len(seen) == 4  # 2 summaries and 2 action item lists
    assert (t.rows[0]["ai_summary"], t.rows[0]["action_items"]) == ("Summary 2", "Ring back")


def test_call_detail_sorts_by_whitelisted_columns_only(db, owner, tenant, five):
    scope = scope_for(db, owner, tenant)
    t = build_call_detail(db, scope, req(sort="duration_seconds", desc=False), context()).tables[0]
    assert [row["duration_seconds"] for row in t.rows] == [10, 20, 30, 40, 50]
    assert [c.key for c in t.columns if c.sortable] == list(SORTABLE)
    # a column it can't sort by (a hand-edited link) gets the usual order, newest first, never an error
    t = build_call_detail(db, scope, req(sort="ai_summary", desc=False), context()).tables[0]
    assert [row["started_at"].hour for row in t.rows] == [14, 13, 12, 11, 10]


def test_call_detail_hides_summaries_without_call_log_access(db, owner, tenant, five, monkeypatch):
    seen = []
    monkeypatch.setattr(model_types, "decrypt_value", lambda t: seen.append(t) or "")
    scope = dataclasses.replace(scope_for(db, owner, tenant), caps=frozenset({Cap.DASHBOARD_VIEW}))
    t = build_call_detail(db, scope, req(), context()).tables[0]
    assert "ai_summary" not in [c.key for c in t.columns] and "ai_summary" not in t.rows[0] and seen == []


def test_call_detail_export_stops_at_the_limit_and_says_so(db, owner, tenant, five, monkeypatch):
    monkeypatch.setattr(exporters, "EXPORT_ROW_LIMIT", 3)
    scope = scope_for(db, owner, tenant)
    r = build_call_detail(db, scope, req(page=2), context(for_export=True))
    assert (len(r.tables[0].rows), r.tables[0].total_rows, r.truncated) == (3, 5, True)
    assert build_call_detail(db, scope, req(), context()).truncated is True  # on screen too (R7)


def test_call_detail_loads_summaries_in_chunks(db, owner, tenant, five, monkeypatch):
    monkeypatch.setattr(call_detail, "SUMMARY_CHUNK", 2)
    summary_reads = []

    def count(conn, cursor, statement, parameters, context, executemany):
        if "ai_summary" in statement:
            summary_reads.append(statement)
    event.listen(db.get_bind(), "before_cursor_execute", count)
    try:
        rows = build_call_detail(db, scope_for(db, owner, tenant), req(), context(for_export=True)).tables[0].rows
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", count)
    assert sorted(row["ai_summary"] for row in rows) == [f"Summary {i}" for i in range(5)]
    assert len(summary_reads) == 3  # 5 ids in chunks of 2
    assert all("call_logs.tenant_id =" in s for s in summary_reads)  # scoped, not by id alone


def test_call_detail_masks_numbers_and_labels_values(db, owner, tenant, five):
    rows = build_call_detail(db, scope_for(db, owner, tenant), req(mask_numbers=True), context()).tables[0].rows
    assert {row["caller_id"] for row in rows} == {"•••111"}
    assert (rows[0]["disposition"], rows[0]["department"], rows[-1]["department"]) == (
        "Answered by Keeva", "Billing", "No department")


def test_call_detail_total_matches_the_call_log(db, owner, tenant, five):
    report_call(db, tenant, is_test=True)
    scope = scope_for(db, owner, tenant)
    _, listed = list_call_logs(db, scope, CallLogFilters(date_from=date(2026, 11, 18), date_to=date(2026, 11, 24)), 1, 1)
    assert build_call_detail(db, scope, req(include_test=True), context()).tables[0].total_rows == listed == 6


def test_call_detail_never_names_another_department_to_a_limited_member(db, staff_limited, tenant):
    report_call(db, tenant, department="billing", transfer_attempts=[SUPPORT_DECLINED])
    t = build_call_detail(db, scope_for(db, staff_limited, tenant), req(), context(departments=("support",))).tables[0]
    assert [row["department"] for row in t.rows] == ["Other departments"]


def test_messages_never_name_another_department_to_a_limited_member(db, staff_limited, tenant):
    report_call(db, tenant, disposition=Disposition.voicemail, department="billing",
                transfer_attempts=[SUPPORT_DECLINED])
    r = build_messages_and_missed(db, scope_for(db, staff_limited, tenant), req(), context(departments=("support",)))
    assert [row["department"] for row in r.tables[0].rows] == ["Other departments"]
    assert "illing" not in r.model_dump_json()


def test_registry_lists_the_reports_in_order_and_each_builds(db, owner, tenant):
    assert list(REPORTS) == ["department_summary", "messages_and_missed", "put_through", "call_detail",
                             "period_summary", "peak_hours", "top_callers", "caller_history", "spam_and_blocked",
                             "staff_dial_out"]
    for key, d in REPORTS.items():
        assert d.key == key and d.title and d.description
        assert d.build(db, scope_for(db, owner, tenant), req(), context()).key == key


def test_caller_sort_refused_when_masked(db, owner, tenant):
    for hour, number in ((10, "+971505550333"), (11, "+971505550111"), (12, "+971505550222")):
        report_call(db, tenant, started_at=datetime(2026, 11, 20, hour), caller_id=number)
    scope = scope_for(db, owner, tenant)
    plain = build_call_detail(db, scope, req(sort="caller_id", desc=False), context()).tables[0]
    assert [row["caller_id"][-3:] for row in plain.rows] == ["111", "222", "333"]
    masked = build_call_detail(db, scope, req(sort="caller_id", desc=False, mask_numbers=True), context()).tables[0]
    assert [row["started_at"].hour for row in masked.rows] == [12, 11, 10]  # newest first, never by number
    assert "caller_id" not in [c.key for c in masked.columns if c.sortable]
