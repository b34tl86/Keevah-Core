from datetime import date, datetime

import pytest

from backend.models import CallBlockEntry, Disposition, MemberRole
from backend.permissions import Cap
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services.reports import render
from backend.services.reports.filters import person_cell
from backend.services.reports.registry import REPORTS
from tests.conftest import make_member
from tests.report_helpers import context, freeze, numbers_ready, report_call, scope_for
from tests.test_roles import custom_role


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    freeze(monkeypatch)  # Tue 24 Nov 2026, 08:00 UTC


def run(db, scope, key, ctx=None, page=1, **filters):
    return REPORTS[key].build(db, scope, ReportRequest(filters=ReportFilters(**filters), page=page), ctx or context())


def rows(result, i=0):
    return {r[next(iter(r))]: r for r in result.tables[i].rows}


def test_period_summary_by_day_counts_outcomes_and_compares_with_the_day_before(db, owner, tenant):
    for day, outcome in ((19, Disposition.completed), (20, Disposition.completed), (20, Disposition.voicemail),
                         (17, Disposition.completed)):
        report_call(db, tenant, started_at=datetime(2026, 11, day, 10), disposition=outcome)
    result = run(db, scope_for(db, owner, tenant), "period_summary", range="custom",
                 date_from=date(2026, 11, 19), date_to=date(2026, 11, 20))
    by = rows(result)
    assert [r["period"] for r in result.tables[0].rows] == ["19 Nov 2026", "20 Nov 2026"]
    assert (by["20 Nov 2026"]["total"], by["20 Nov 2026"]["voicemail"]) == (2, 1)
    assert by["19 Nov 2026"]["change"] == "↑ 1 call on the day before"  # the 18th had none; the 17th isn't read
    assert by["20 Nov 2026"]["change"] == "↑ 1 call on the day before"
    assert result.tables[0].total["total"] == 3 and result.chips[1] == "Totals by day"


def test_period_summary_weeks_are_cut_at_the_dates_and_compare_like_for_like(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 11, 11, 10))  # before any span read
    report_call(db, tenant, started_at=datetime(2026, 11, 16, 10))  # in 13–17 Nov, the 5 days before 18–22 Nov
    report_call(db, tenant, started_at=datetime(2026, 11, 18, 10))
    report_call(db, tenant, started_at=datetime(2026, 11, 24, 7))  # today, before 08:00
    result = run(db, scope_for(db, owner, tenant), "period_summary", range="custom", date_from=date(2026, 11, 18),
                 date_to=date(2026, 11, 24), period_by="week")
    assert [r["period"] for r in result.tables[0].rows] == ["18–22 Nov 2026", "23–24 Nov 2026"]
    assert result.tables[0].rows[0]["change"] == "Same as the 5 days before"  # 1 call against 1 (the 16th)
    # 23–24 Nov runs to today: compared with 21 Nov 00:00 – 22 Nov 08:00, which had none.
    assert result.tables[0].rows[1]["change"] == "↑ 1 call on the 2 days before by this time"
    assert result.subtitle == "Calls by week" and result.tables[0].title == "By week"


def test_period_summary_marks_purged_periods(db, owner, tenant):
    tenant.retention_days = 3  # cut-off: 21 Nov 08:00 UTC
    db.commit()
    report_call(db, tenant, started_at=datetime(2026, 11, 22, 10))
    result = run(db, scope_for(db, owner, tenant), "period_summary")  # last 7 days, by day
    by = rows(result)
    assert all(by[d]["total"] is None and by[d]["change"] == "Not kept"
               for d in ("18 Nov 2026", "19 Nov 2026", "20 Nov 2026", "21 Nov 2026"))  # 21st starts before the cut-off
    assert by["22 Nov 2026"]["total"] == 1 and by["22 Nov 2026"]["change"] is None  # compared with a day not kept
    assert (by["23 Nov 2026"]["total"], by["23 Nov 2026"]["change"]) == (0, "↓ 1 call on the day before")  # a real 0
    assert result.tables[0].total["total"] == 1


def test_period_summary_has_no_stat_cards_and_no_calls_gives_zero_rows(db, owner, tenant):
    result = run(db, scope_for(db, owner, tenant), "period_summary")
    assert result.cards == [] and len(result.tables[0].rows) == 7
    assert result.tables[0].total["total"] == 0 and result.tables[0].total["average_seconds"] is None


def test_peak_hours_counts_by_local_weekday_and_hour(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 11, 20, 6, 30))  # Fri 10:30 in Dubai
    report_call(db, tenant, started_at=datetime(2026, 11, 20, 6, 45))
    report_call(db, tenant, started_at=datetime(2026, 11, 23, 5, 0))  # Mon 09:00 in Dubai
    result = run(db, scope_for(db, owner, tenant), "peak_hours", ctx=context(time_zone="Asia/Dubai"))
    by = rows(result)
    assert list(by) == ["09:00", "10:00"] and (by["10:00"]["fri"], by["09:00"]["mon"]) == (2, 1)
    assert result.tables[0].total == {"hour": "Total", "mon": 1, "tue": 0, "wed": 0, "thu": 0, "fri": 2, "sat": 0,
                                      "sun": 0, "total": 3}
    assert result.heatmap.columns == ["09:00", "10:00"] and result.heatmap.values[4] == [0, 2]
    assert result.cards == [] and result.subtitle == "Calls by weekday and hour"


def test_peak_hours_with_no_calls_has_no_heatmap_and_no_rows(db, owner, tenant):
    result = run(db, scope_for(db, owner, tenant), "peak_hours")
    assert result.heatmap is None and result.tables[0].rows == [] and result.tables[0].total["total"] == 0


def test_period_summary_weeks_read_every_previous_period_not_just_the_first_ones(db, owner, tenant):
    for day in (10, 10, 10, 17, 17, 17, 17):  # 9–15 Nov is the week before 16–22 Nov
        report_call(db, tenant, started_at=datetime(2026, 11, day, 10))
    result = run(db, scope_for(db, owner, tenant), "period_summary", range="custom", date_from=date(2026, 11, 15),
                 date_to=date(2026, 11, 24), period_by="week")  # starts on a Sunday: a one-day first week
    by = rows(result)
    assert [r["period"] for r in result.tables[0].rows] == ["15 Nov 2026", "16–22 Nov 2026", "23–24 Nov 2026"]
    assert (by["16–22 Nov 2026"]["total"], by["16–22 Nov 2026"]["change"]) == (4, "↑ 1 call on the 7 days before")


def test_period_summary_a_long_month_after_a_short_first_month_reads_its_whole_comparison(db, owner, tenant):
    for stamp in (datetime(2026, 10, 10, 10), datetime(2026, 10, 10, 11), datetime(2026, 10, 29, 10),
                  datetime(2026, 11, 5, 10), datetime(2026, 11, 5, 11), datetime(2026, 11, 5, 12)):
        report_call(db, tenant, started_at=stamp)
    result = run(db, scope_for(db, owner, tenant), "period_summary", range="custom", date_from=date(2026, 10, 28),
                 date_to=date(2026, 11, 24), period_by="month")
    by = rows(result)
    assert list(by) == ["28–31 Oct 2026", "1–24 Nov 2026"]
    assert (by["28–31 Oct 2026"]["total"], by["28–31 Oct 2026"]["change"]) == (1, "↑ 1 call on the 4 days before")
    # 1 Nov 00:00 – 24 Nov 08:00 against 8 Oct 00:00 – 1 Nov 08:00: 3 calls and 3 calls (10 Oct x2, 29 Oct)
    assert (by["1–24 Nov 2026"]["total"], by["1–24 Nov 2026"]["change"]) == (3, "Same as the 24 days before by this time")


def test_period_summary_months_count_and_compare(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 10, 20, 10))
    result = run(db, scope_for(db, owner, tenant), "period_summary", range="custom", date_from=date(2026, 10, 1),
                 date_to=date(2026, 11, 24), period_by="month")
    by = rows(result)
    assert (by["Oct 2026"]["total"], by["Oct 2026"]["change"]) == (1, "↑ 1 call on the 31 days before")
    assert (by["1–24 Nov 2026"]["total"], by["1–24 Nov 2026"]["change"]) == (
        0, "↓ 1 call on the 24 days before by this time")
    assert [row.total for row in result.bars.rows] == [1, 0]


def test_period_summary_days_follow_the_local_clock_across_a_clock_change(db, owner, tenant):
    # New York's clocks go back at 06:00 UTC on Sun 1 Nov 2026: 1 Nov is 25 hours long, 04:00 UTC to 05:00 UTC.
    for stamp in (datetime(2026, 11, 1, 3, 30), datetime(2026, 11, 1, 4, 30), datetime(2026, 11, 2, 4, 30),
                  datetime(2026, 11, 2, 5, 30)):
        report_call(db, tenant, started_at=stamp)
    result = run(db, scope_for(db, owner, tenant), "period_summary", ctx=context(time_zone="America/New_York"),
                 range="custom", date_from=date(2026, 10, 31), date_to=date(2026, 11, 2))
    by = rows(result)
    assert [(p, by[p]["total"]) for p in by] == [("31 Oct 2026", 1), ("1 Nov 2026", 2), ("2 Nov 2026", 1)]


def test_peak_hours_on_both_sides_of_a_clock_change(db, owner, tenant):
    for stamp in (datetime(2026, 11, 1, 3, 30),   # Sat 31 Oct 23:30 EDT
                  datetime(2026, 11, 1, 5, 30),   # Sun 01:30 EDT
                  datetime(2026, 11, 1, 6, 30),   # Sun 01:30 EST, the hour repeated
                  datetime(2026, 11, 1, 7, 30)):  # Sun 02:30 EST
        report_call(db, tenant, started_at=stamp)
    result = run(db, scope_for(db, owner, tenant), "peak_hours", ctx=context(time_zone="America/New_York"),
                 range="custom", date_from=date(2026, 10, 30), date_to=date(2026, 11, 3))
    by = rows(result)
    assert (by["23:00"]["sat"], by["01:00"]["sun"], by["02:00"]["sun"]) == (1, 2, 1)
    assert result.tables[0].total["total"] == 4 and result.heatmap.columns[0] == "01:00"


def test_a_period_summary_with_a_purged_period_downloads_in_every_format(db, owner, tenant):
    import io

    from openpyxl import load_workbook
    from pypdf import PdfReader

    from backend.services.reports import exporters

    tenant.retention_days = 3
    db.commit()
    report_call(db, tenant, started_at=datetime(2026, 11, 22, 10))
    result = run(db, scope_for(db, owner, tenant), "period_summary", ctx=context(for_export=True))
    assert "Not kept" in "".join(exporters.to_csv(result))
    sheet = load_workbook(io.BytesIO(exporters.to_xlsx(result))).worksheets[0]
    cells = [c.value for row in sheet.iter_rows() for c in row]
    assert "Not kept" in cells and None in cells
    pdf = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(exporters.to_pdf(result))).pages)
    assert "Not kept" in pdf


# --- Spam and blocked, and Staff dial-out

SARA_OUT = {"department": None, "person": "Sara Ali", "style": "cold", "outcome": "put_through", "notes_due": False,
            "dialled": "+971501234567", "contact": "Acme Supplies"}
OMAR_OUT = {**SARA_OUT, "person": "Omar Haddad", "outcome": "no_answer", "dialled": "+971509999888", "contact": None}
STAFF = context(people_departments={"Sara Ali": "billing", "Omar Haddad": "support"})  # what the router passes


def test_spam_report_lists_blocked_and_spam_with_reasons(db, owner, tenant):
    report_call(db, tenant, disposition=Disposition.blocked, end_reason="blocked_message", caller_id="+971505550101")
    report_call(db, tenant, spam_reason="no_speech")
    report_call(db, tenant)  # neither: not listed
    result = run(db, scope_for(db, owner, tenant), "spam_and_blocked", mask_numbers=True)
    assert result.tables[0].total_rows == 2 and {r["caller_id"] for r in result.tables[0].rows} >= {"•••101"}
    # Only reasons with calls, in REASONS order (preflight F27)
    assert [(r["reason"], r["calls"]) for r in result.tables[1].rows] == [
        ("Blocked: played a message", 1), ("Likely spam: said nothing", 1)]
    assert result.tables[1].total == {"reason": "Total", "calls": 2} and result.cards == []


def test_spam_report_names_each_reason_and_lists_newest_first(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 11, 19, 10), disposition=Disposition.blocked,
                end_reason="blocked_hang_up")
    report_call(db, tenant, started_at=datetime(2026, 11, 20, 10), disposition=Disposition.blocked,
                end_reason="hangup")  # any other end reason is plain "Blocked"
    report_call(db, tenant, started_at=datetime(2026, 11, 21, 10), spam_reason="many_calls", caller_id_name="ROBO")
    report_call(db, tenant, started_at=datetime(2026, 11, 22, 10), disposition=Disposition.blocked,
                end_reason="blocked_fallback")
    result = run(db, scope_for(db, owner, tenant), "spam_and_blocked")
    calls = result.tables[0]
    assert [r["reason"] for r in calls.rows] == ["Blocked: sent to the fallback", "Likely spam: many calls in a short time",
                                                "Blocked", "Blocked: hung up"]
    assert calls.rows[1]["caller_id_name"] == "ROBO" and calls.rows[0]["outcome"] == "Blocked"
    assert [r["reason"] for r in result.tables[1].rows] == [
        "Blocked: hung up", "Blocked: sent to the fallback", "Blocked", "Likely spam: many calls in a short time"]
    paged = run(db, scope_for(db, owner, tenant), "spam_and_blocked", page=2).tables[0]
    assert paged.rows == [] and paged.total_rows == 4  # one page holds them all


def test_spam_report_hides_platform_and_list_without_calls_block(db, owner, tenant, bluebay):
    db.add_all([CallBlockEntry(tenant_id=tenant.id, list="block", kind="number", value="971505550101",
                               label="+971 50 555 0101"),
                CallBlockEntry(tenant_id=tenant.id, list="allow", kind="number", value="971505550202", label="allowed"),
                CallBlockEntry(tenant_id=None, list="block", kind="prefix", value="1900", label="platform"),
                CallBlockEntry(tenant_id=bluebay.id, list="block", kind="number", value="447700900123", label="theirs")])
    db.commit()
    report_call(db, tenant, disposition=Disposition.blocked, end_reason="blocked_hang_up")
    listed = run(db, scope_for(db, owner, tenant), "spam_and_blocked").tables
    assert [t.key for t in listed] == ["calls", "reasons", "block_list"]
    assert [r["label"] for r in listed[2].rows] == ["+971 50 555 0101"]  # no allow entry, platform or other org
    reader = make_member(db, tenant, "reader@test.com", custom_role(db, tenant, "Reader", Cap.REPORTS_VIEW))
    assert [t.key for t in run(db, scope_for(db, reader, tenant), "spam_and_blocked").tables] == ["calls", "reasons"]


def test_spam_report_block_list_words_and_masking(db, owner, tenant):
    db.add_all([CallBlockEntry(tenant_id=tenant.id, list="block", kind="prefix", value="97150555", label="+971 50 555",
                               source="auto", blocked_calls=2),
                CallBlockEntry(tenant_id=tenant.id, list="block", kind="number", value="971505550101",
                               label="+971 50 555 0101", source="call", blocked_calls=7,
                               last_blocked_at=datetime(2026, 11, 20, 9)),
                CallBlockEntry(tenant_id=tenant.id, list="block", kind="number", value="971505550999",
                               label="+971 50 555 0999")])
    db.commit()
    table = run(db, scope_for(db, owner, tenant), "spam_and_blocked", mask_numbers=True).tables[2]
    assert [(r["label"], r["kind"], r["source"], r["blocked_calls"]) for r in table.rows] == [
        ("•••101", "This number", "From a call", 7),
        ("•••555", "Numbers starting with", "Automatically, as likely spam", 2),
        ("•••999", "This number", "By hand", 0)]
    assert table.rows[0]["last_blocked_at"] == datetime(2026, 11, 20, 9)
    assert [c.label for c in table.columns] == ["Number", "Matches", "Added", "Calls blocked, all time", "Last blocked"]


def test_spam_report_has_no_block_list_for_all_organisations(db, super_admin, tenant):
    assert [t.key for t in run(db, scope_for(db, super_admin), "spam_and_blocked").tables] == ["calls", "reasons"]


def test_dial_out_counts_tries_by_person(db, owner, tenant):
    report_call(db, tenant, transfer_attempts=[SARA_OUT])
    report_call(db, tenant, transfer_attempts=[OMAR_OUT, {**OMAR_OUT, "outcome": "put_through"}])
    report_call(db, tenant, transfer_attempts=[])  # no dial-out: not read
    result = run(db, scope_for(db, owner, tenant), "staff_dial_out", ctx=STAFF)
    assert [t.key for t in result.tables] == ["calls", "by_person"]  # the long table first (preflight F3)
    assert {r["name"]: (r["put_through"], r["not_answered"], r["total"]) for r in result.tables[1].rows} == {
        "Sara Ali": (1, 0, 1), "Omar Haddad": (1, 1, 2)}
    assert len(result.tables[0].rows) == 3 and result.tables[0].total_rows == 3
    assert run(db, scope_for(db, owner, tenant), "staff_dial_out", ctx=STAFF,
               people=["Sara Ali"]).tables[1].total["total"] == 1


def test_dial_out_calls_table_words_masking_and_order(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 11, 19, 10), transfer_attempts=[SARA_OUT])
    report_call(db, tenant, started_at=datetime(2026, 11, 21, 10),
                transfer_attempts=[{"department": "support", "style": "warm", "outcome": "declined", "notes_due": False},
                                   OMAR_OUT])  # a try to a department isn't a dial-out
    result = run(db, scope_for(db, owner, tenant), "staff_dial_out", ctx=STAFF, mask_numbers=True)
    assert [(r["person"], r["dialled"], r["contact"], r["outcome"]) for r in result.tables[0].rows] == [
        ("Omar Haddad", "•••888", None, "Not answered"), ("Sara Ali", "•••567", "Acme Supplies", "Put through")]
    assert [r["name"] for r in result.tables[1].rows] == ["Omar Haddad", "Sara Ali"]
    assert result.tables[1].total == {"name": "Total", "put_through": 1, "not_answered": 1, "total": 2}
    assert "+971501234567" not in str(result.model_dump()) and result.cards == []


def test_dial_out_departments_filter_picks_tries(db, owner, tenant):
    report_call(db, tenant, transfer_attempts=[SARA_OUT, OMAR_OUT])
    result = run(db, scope_for(db, owner, tenant), "staff_dial_out", ctx=STAFF, departments=["support"])
    assert [r["person"] for r in result.tables[0].rows] == ["Omar Haddad"]


def test_dial_out_pages_the_calls_table(db, owner, tenant):
    report_call(db, tenant, transfer_attempts=[SARA_OUT] * 3)
    scope = scope_for(db, owner, tenant)
    req = ReportRequest(page=2, page_size=10)
    assert REPORTS["staff_dial_out"].build(db, scope, req, STAFF).tables[0].rows == []
    first = REPORTS["staff_dial_out"].build(db, scope, req.model_copy(update={"page": 1}), STAFF).tables[0]
    assert (len(first.rows), first.total_rows, first.page, first.page_size) == (3, 3, 1, 10)


def test_dial_out_hides_other_department_attempts(db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing"])
    report_call(db, tenant, department="billing", transfer_attempts=[SARA_OUT, OMAR_OUT])
    result = run(db, scope_for(db, lead, tenant), "staff_dial_out", ctx=STAFF)
    assert [r["name"] for r in result.tables[1].rows] == ["Sara Ali", "Other departments"]
    assert [r["person"] for r in result.tables[0].rows] == ["Sara Ali"]  # Omar's try isn't listed
    assert "+971509999888" not in str(result.model_dump()) and "Omar" not in str(result.model_dump())


def test_spam_and_dial_out_count_the_rows_they_list(db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing"])
    report_call(db, tenant, department="billing", transfer_attempts=[SARA_OUT, OMAR_OUT, SARA_OUT])
    report_call(db, tenant, department="billing", disposition=Disposition.blocked, end_reason="blocked_hang_up")
    report_call(db, tenant, department="billing")
    scope = scope_for(db, lead, tenant)
    counts = {key: render.count_rows(db, scope, REPORTS[key], ReportRequest(), STAFF)
              for key in ("spam_and_blocked", "staff_dial_out")}
    assert counts == {"spam_and_blocked": 1, "staff_dial_out": 2}  # Omar's try is in another department


def test_person_cell_follows_the_viewers_departments(db, owner, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing"])
    full, limited = scope_for(db, owner, tenant), scope_for(db, lead, tenant)
    assert [person_cell("Omar Haddad", "support", full), person_cell(None, None, full)] == [
        "Omar Haddad", "No one by name"]
    assert [person_cell("Sara Ali", "billing", limited), person_cell("Omar Haddad", "support", limited),
            person_cell(None, None, limited)] == ["Sara Ali", "Other departments", "Other departments"]


@pytest.mark.parametrize("key", ["spam_and_blocked", "staff_dial_out"])
def test_spam_and_dial_out_download_their_calls_in_every_format(db, owner, tenant, key):
    import io

    from openpyxl import load_workbook
    from pypdf import PdfReader

    from backend.services.reports import exporters

    db.add(CallBlockEntry(tenant_id=tenant.id, list="block", kind="number", value="971505550101",
                          label="+971 50 555 0101"))
    db.commit()
    report_call(db, tenant, disposition=Disposition.blocked, end_reason="blocked_hang_up", caller_id="+971505550101")
    report_call(db, tenant, transfer_attempts=[SARA_OUT])
    ctx = context(for_export=True, people_departments=STAFF.people_departments)
    result = run(db, scope_for(db, owner, tenant), key, ctx=ctx)
    word = "Blocked: hung up" if key == "spam_and_blocked" else "Acme Supplies"
    assert word in "".join(exporters.to_csv(result))  # the CSV holds the Calls table, tables[0]
    cells = [c.value for sheet in load_workbook(io.BytesIO(exporters.to_xlsx(result))).worksheets
             for row in sheet.iter_rows() for c in row]
    assert word in cells
    assert word in "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(exporters.to_pdf(result))).pages)


def _every_format(result) -> str:
    """The result as the screen gets it, and as each download writes it, in one string."""
    import io

    from openpyxl import load_workbook
    from pypdf import PdfReader

    from backend.services.reports import exporters

    cells = [str(c.value) for sheet in load_workbook(io.BytesIO(exporters.to_xlsx(result))).worksheets
             for row in sheet.iter_rows() for c in row if c.value is not None]
    pdf = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(exporters.to_pdf(result))).pages)
    return "\n".join([result.model_dump_json(), "".join(exporters.to_csv(result)), *cells, pdf])


def test_masked_spam_report_never_shows_a_carrier_name_that_is_the_number(db, owner, tenant):
    report_call(db, tenant, spam_reason="no_speech", caller_id="+971505550101", caller_id_name="+971505550101")
    report_call(db, tenant, spam_reason="no_speech", caller_id="+971505550202", caller_id_name="ROBO CALLER")
    scope = scope_for(db, owner, tenant)
    masked = run(db, scope, "spam_and_blocked", ctx=context(for_export=True), mask_numbers=True)
    assert [r["caller_id_name"] for r in masked.tables[0].rows] == ["ROBO CALLER", None]
    shown = _every_format(masked)
    assert not any(run_ in shown for run_ in ("971505550101", "0101", "5550", "97150"))
    plain = run(db, scope, "spam_and_blocked")
    assert [r["caller_id_name"] for r in plain.tables[0].rows] == ["ROBO CALLER", "+971505550101"]


def test_masked_dial_out_never_shows_a_contact_saved_as_its_number(db, owner, tenant):
    report_call(db, tenant, transfer_attempts=[{**SARA_OUT, "contact": "+971501234567"}])
    scope = scope_for(db, owner, tenant)
    masked = run(db, scope, "staff_dial_out", ctx=context(for_export=True, people_departments=STAFF.people_departments),
                 mask_numbers=True)
    assert masked.tables[0].rows[0]["contact"] is None
    assert not any(run_ in _every_format(masked) for run_ in ("971501234567", "1234", "50123"))
    assert run(db, scope, "staff_dial_out", ctx=STAFF).tables[0].rows[0]["contact"] == "+971501234567"


# --- Top and repeat callers, Caller history, and the cross-report checks

A, A_LOCAL, B, C = "+971501234567", "0501234567", "+971509876543", "+447700900123"


def test_top_callers_groups_forms_of_one_number_and_lists_repeat_callers_only(db, owner, tenant):
    for n in (A, A_LOCAL, A, B, B, C):
        report_call(db, tenant, caller_id=n, caller_name="Sam" if n == A_LOCAL else None)
    numbers_ready(db)
    result = run(db, scope_for(db, owner, tenant), "top_callers")
    assert [(r["number"], r["calls"], r["caller_name"]) for r in result.tables[0].rows] == [(A, 3, "Sam"), (B, 2, None)]
    assert result.tables[0].total_rows == 2


def test_top_callers_columns_counts_and_order(db, owner, tenant):
    report_call(db, tenant, caller_id=B, started_at=datetime(2026, 11, 19, 9), disposition=Disposition.transferred)
    report_call(db, tenant, caller_id=B, started_at=datetime(2026, 11, 21, 9), disposition=Disposition.voicemail)
    report_call(db, tenant, caller_id=A, started_at=datetime(2026, 11, 20, 9), caller_name="Old name")
    report_call(db, tenant, caller_id=A, started_at=datetime(2026, 11, 22, 9), caller_name="New name",
                caller_company=None)
    numbers_ready(db)
    result = run(db, scope_for(db, owner, tenant), "top_callers")
    table = result.tables[0]
    assert (result.subtitle, table.key, table.title) == ("Callers who rang more than once", "callers", "Callers")
    assert [c.label for c in table.columns] == ["Caller number", "Caller name", "Company", "Calls", "Put through",
                                                "Messages", "First call", "Last call"]
    assert not any(c.sortable for c in table.columns)
    assert [r["number"] for r in table.rows] == [A, B]  # two calls each: the latest call first
    a, b = table.rows
    assert (a["caller_name"], a["caller_company"]) == ("New name", "Globex")  # the newest non-empty of each
    assert (b["put_through"], b["messages"], b["first_call"].day, b["last_call"].day) == (1, 1, 19, 21)
    page = run(db, scope_for(db, owner, tenant), "top_callers", page=2).tables[0]
    assert page.total_rows == 2 and page.page == 2 and page.rows == []


def test_top_callers_never_groups_unknown_numbers(db, owner, tenant):
    for n in ("anonymous", "anonymous", "201", "201", "0"):
        report_call(db, tenant, caller_id=n)
    numbers_ready(db)
    assert run(db, scope_for(db, owner, tenant), "top_callers").tables[0].total_rows == 0


def test_repeat_callers_equal_across_reports(db, owner, tenant):
    from backend.services.reports.department_summary import build_department_summary

    for n in (A, A_LOCAL, B, "+971 50 987 6543", C, "anonymous", "anonymous"):
        report_call(db, tenant, caller_id=n)
    scope = scope_for(db, owner, tenant)
    before = build_department_summary(db, scope, ReportRequest(), context()).tables[0].total["repeat_callers"]
    numbers_ready(db)
    after = build_department_summary(db, scope, ReportRequest(), context()).tables[0].total["repeat_callers"]
    assert before == after == run(db, scope, "top_callers").tables[0].total_rows == 2


def test_one_number_ringing_two_organisations_is_not_a_repeat_caller(db, super_admin, tenant, bluebay):
    from backend.services.reports.department_summary import build_department_summary

    report_call(db, tenant, caller_id=A)
    report_call(db, bluebay, caller_id=A)
    scope = scope_for(db, super_admin)  # every organisation
    for _ in ("before the numbers are filled", "after"):
        assert build_department_summary(db, scope, ReportRequest(), context()).tables[0].total["repeat_callers"] == 0
        numbers_ready(db)


def test_top_callers_counts_only_scoped_calls(db, tenant, bluebay):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    report_call(db, tenant, caller_id=A, department="support")
    report_call(db, tenant, caller_id=A, department="billing")  # not theirs
    report_call(db, bluebay, caller_id=A)
    report_call(db, bluebay, caller_id=A)  # another organisation's
    numbers_ready(db)
    assert run(db, scope_for(db, lead, tenant), "top_callers").tables[0].total_rows == 0


def test_history_hides_opted_out_caller_names_totals_match(db, owner, tenant):
    from backend.services import caller_data

    for when in (10, 11):
        report_call(db, tenant, caller_id=A_LOCAL, started_at=datetime(2026, 11, 20, when), caller_name="Sam Lee")
    numbers_ready(db)
    scope = scope_for(db, owner, tenant)
    shown = run(db, scope, "caller_history", caller_number=A)
    assert shown.tables[0].total_rows == 2 and shown.tables[0].rows[0]["caller_name"] == "Sam Lee"
    assert shown.tables[0].rows[0]["ai_summary"] == "Asked about an invoice."
    caller_data.set_opt_out(caller_data.find_caller(db, tenant, A), True, "owner@test.com")
    db.commit()
    hidden = run(db, scope, "caller_history", caller_number=A)
    assert hidden.tables[0].total_rows == 2
    assert all(r[k] is None for r in hidden.tables[0].rows
               for k in ("caller_name", "caller_company", "reference_number", "ai_summary", "action_items"))
    assert all(r["caller_name"] is None for r in run(db, scope, "top_callers").tables[0].rows)


def test_opted_out_numbers_finds_only_the_opted_out(db, tenant, bluebay):
    from backend.services import caller_data

    report_call(db, tenant, caller_id=A)
    caller_data.set_opt_out(caller_data.find_caller(db, tenant, A), True, "owner@test.com")
    caller_data.set_opt_out(caller_data.find_caller(db, bluebay, B), True, "owner@test.com")
    db.commit()
    assert caller_data.opted_out_numbers(db, tenant.id, [A, B, C, A]) == {A}  # B is Bluebay's, not this organisation's
    assert caller_data.opted_out_numbers(db, tenant.id, []) == set()


def test_caller_history_lists_every_call_newest_first_with_its_columns(db, owner, tenant):
    report_call(db, tenant, caller_id=A_LOCAL, started_at=datetime(2026, 11, 19, 9), action_items=["Ring back"])
    report_call(db, tenant, caller_id=A, started_at=datetime(2026, 11, 21, 9), department="billing",
                disposition=Disposition.transferred, put_through_to="Sara Ali")
    report_call(db, tenant, caller_id=B, started_at=datetime(2026, 11, 22, 9))  # another caller
    numbers_ready(db)
    result = run(db, scope_for(db, owner, tenant), "caller_history", caller_number="050 123 4567")
    table = result.tables[0]
    assert (result.key, result.subtitle, table.key, table.title) == (
        "caller_history", "Every call from one number", "calls", "Calls")
    assert [c.label for c in table.columns] == [
        "Date and time", "Outcome", "Department", "Length", "Caller name", "Company", "Reference",
        "Reason for calling", "Put through to", "Summary", "Action items"]
    assert [r["started_at"].day for r in table.rows] == [21, 19]
    assert (table.rows[0]["outcome"], table.rows[0]["department"], table.rows[0]["put_through_to"]) == (
        "Put through", "Billing", "Sara Ali")
    assert table.rows[1]["action_items"] == "Ring back"
    assert "Caller number: 050 123 4567" in result.chips  # the chips say what was asked


def test_caller_builders_refuse_without_calls_view_or_one_organisation(db, tenant, super_admin):
    from backend.services.reports.registry import Refused

    reader = make_member(db, tenant, "reader@test.com", custom_role(db, tenant, "Reader", Cap.REPORTS_VIEW))
    for key in ("top_callers", "caller_history"):
        for scope in (scope_for(db, reader, tenant), scope_for(db, super_admin)):  # no calls.view; all organisations
            with pytest.raises(Refused):
                run(db, scope, key, caller_number=A)
            with pytest.raises(Refused):
                REPORTS[key].count(db, scope, ReportRequest(filters=ReportFilters(caller_number=A)), context())


def test_caller_history_without_a_number_lists_nothing(db, owner, tenant):
    report_call(db, tenant, caller_id="anonymous")  # a NULL caller_e164: must not match "no number"
    numbers_ready(db)
    assert run(db, scope_for(db, owner, tenant), "caller_history").tables[0].total_rows == 0


def test_caller_reports_count_the_rows_they_list(db, owner, tenant):
    for n in (A, A_LOCAL, A, B, B, C):
        report_call(db, tenant, caller_id=n)
    numbers_ready(db)
    scope, ctx = scope_for(db, owner, tenant), context(for_export=True)
    asked = ReportRequest(filters=ReportFilters(caller_number=A))
    count = {key: render.count_rows(db, scope, REPORTS[key], asked, ctx) for key in ("top_callers", "caller_history")}
    # Top callers: the callers it lists. Caller history: every form of A (the raw caller_id clause would count 2).
    assert count == {"top_callers": 1, "caller_history": 3}
    assert render.count_rows(db, scope, REPORTS["top_callers"], ReportRequest(), ctx) == 2
    assert render.count_rows(db, scope, REPORTS["caller_history"], ReportRequest(), ctx) == 0


def test_every_new_report_stays_in_the_viewers_scope(db, tenant, bluebay):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    for t, dept in ((tenant, "support"), (tenant, "billing"), (bluebay, "support")):
        for _ in range(2):
            report_call(db, t, caller_id=A, department=dept, disposition=Disposition.blocked,
                        end_reason="blocked_hang_up", transfer_attempts=[{**SARA_OUT, "department": dept}])
    numbers_ready(db)
    scope = scope_for(db, lead, tenant)
    ctx = context(people_departments={"Sara Ali": "support"}, departments=("support",))  # as the router gives the lead
    counted = {"period_summary": lambda r: r.tables[0].total["total"],
               "peak_hours": lambda r: r.tables[0].total["total"],
               "top_callers": lambda r: r.tables[0].rows[0]["calls"],
               "caller_history": lambda r: r.tables[0].total_rows,
               "spam_and_blocked": lambda r: r.tables[0].total_rows,
               "staff_dial_out": lambda r: r.tables[1].total["total"]}  # dial-out's By person is tables[1] (F3)
    for key, count in counted.items():
        result = run(db, scope, key, ctx=ctx, caller_number=A)
        assert count(result) == 2, key  # their own two calls, never billing's or Bluebay's
        assert "Billing" not in str(result.model_dump()), key


def test_masked_new_reports_never_show_a_full_number(db, owner, tenant):
    report_call(db, tenant, caller_id=A, disposition=Disposition.blocked, end_reason="blocked_hang_up",
                transfer_attempts=[SARA_OUT])
    report_call(db, tenant, caller_id=A, spam_reason="no_speech", caller_name=A, caller_id_name=A)
    db.add(CallBlockEntry(tenant_id=tenant.id, list="block", kind="number", value="971501234567", label=A))
    db.commit()
    numbers_ready(db)
    ctx = context(for_export=True, people_departments=STAFF.people_departments)
    for key in ("top_callers", "caller_history", "spam_and_blocked", "staff_dial_out"):
        shown = _every_format(run(db, scope_for(db, owner, tenant), key, ctx=ctx, caller_number=A, mask_numbers=True))
        assert "1234567" not in shown, key
