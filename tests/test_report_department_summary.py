import os
import time
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import insert

from backend.models import CallLog, Disposition
from backend.models import types as model_types
from backend.schemas.reports import ReportFilters, ReportRequest
from backend.services.call_service import CallLogFilters, list_call_logs
from backend.services.reports.department_summary import build_department_summary
from tests.report_helpers import END, START, SUPPORT_DECLINED, context, freeze, report_call, scope_for

A, B = "+971505550101", "+971505550202"
BILLING_ACCEPTED = {**SUPPORT_DECLINED, "department": "billing", "outcome": "accepted"}


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    freeze(monkeypatch)


@pytest.fixture
def mixed_calls(db, tenant):
    spec = [("billing", "completed"), ("billing", "completed"), ("billing", "transferred"), ("billing", "voicemail"),
            ("billing", "abandoned"), ("support", "transferred"), ("support", "voicemail"), ("support", "blocked"),
            (None, "completed"), (None, "voicemail"), (None, "abandoned"), (None, "completed")]
    calls = [report_call(db, tenant, department=d, disposition=Disposition(o), started_at=datetime(2026, 11, 20, 9 + i % 8))
             for i, (d, o) in enumerate(spec)]
    calls += [report_call(db, tenant, department="billing", is_test=True) for _ in range(2)]
    calls.append(report_call(db, tenant, department="billing", started_at=datetime(2026, 11, 10)))  # before the dates
    return calls


def run(db, scope, ctx=None, **filters):
    return build_department_summary(db, scope, ReportRequest(filters=ReportFilters(**filters)), ctx or context())


def card(result, key):
    return next(c for c in result.cards if c.key == key)


def test_totals_match_the_raw_calls(db, owner, tenant, mixed_calls):
    r = run(db, scope_for(db, owner, tenant))
    raw = [c for c in mixed_calls if not c.is_test and START <= c.started_at < END]
    table = r.tables[0]
    assert [c.key for c in r.cards] == ["total", "answered", "put_through", "messages", "abandoned", "wait"]
    assert card(r, "total").value == table.total["total"] == sum(row["total"] for row in table.rows) == len(raw) == 12
    for outcome in ("completed", "transferred", "voicemail", "abandoned", "blocked"):
        assert table.total[outcome] == sum(c.disposition.value == outcome for c in raw)
    assert [row["department"] for row in table.rows] == ["Billing", "Support", "No department"]
    assert [b.total for b in r.bars.rows] == [row["total"] for row in table.rows]
    assert [s.key for s in r.bars.series] == ["completed", "transferred", "voicemail", "abandoned", "blocked"]
    assert r.bars.rows[0].values == [2, 1, 1, 1, 0]  # Billing, in series order
    assert all(sum(b.values) == b.total for b in r.bars.rows)
    assert sum(map(sum, r.heatmap.values)) == len(raw)


def test_total_matches_the_call_log_for_the_same_dates(db, owner, tenant, mixed_calls):
    scope = scope_for(db, owner, tenant)
    _, listed = list_call_logs(db, scope, CallLogFilters(date_from=date(2026, 11, 18), date_to=date(2026, 11, 24)), 1, 1)
    assert card(run(db, scope, include_test=True), "total").value == listed == 14


def test_repeat_callers_count_real_numbers_only(db, owner, tenant):
    for dept, number in [("billing", A), ("billing", A), ("support", A), ("billing", B), ("support", B),
                         ("billing", "0"), ("billing", "0"), ("billing", "12345"), ("billing", "12345"),
                         ("billing", "anonymous"), ("billing", "anonymous")]:
        report_call(db, tenant, department=dept, caller_id=number)
    table = run(db, scope_for(db, owner, tenant)).tables[0]
    rows = {row["department"]: row for row in table.rows}
    assert (rows["Billing"]["repeat_callers"], rows["Support"]["repeat_callers"]) == (1, 0)
    assert table.total["repeat_callers"] == 2  # A and B over the whole period, not the sum of the rows


def test_put_through_rate_and_warm_share(db, owner, tenant):
    for warm in (True, False):
        report_call(db, tenant, department="billing", disposition=Disposition.transferred, transfer_warm=warm)
    for _ in range(2):
        report_call(db, tenant, department="billing")
    r = run(db, scope_for(db, owner, tenant))
    assert r.tables[0].rows[0]["put_through_rate"] == 0.5
    assert (card(r, "put_through").value, card(r, "put_through").note) == (2, "50% of calls · 50% warm")
    assert (card(r, "answered").display, card(r, "answered").note) == ("2", "50% of calls")


def test_messages_card_counts_not_returned(db, owner, tenant):
    report_call(db, tenant, disposition=Disposition.voicemail, returned_at=datetime(2026, 11, 21))
    report_call(db, tenant, disposition=Disposition.voicemail)
    assert card(run(db, scope_for(db, owner, tenant)), "messages").note == "1 not returned"


def test_total_and_abandoned_compare_with_the_period_before_by_this_time(db, owner, tenant):
    for d in (Disposition.completed, Disposition.completed, Disposition.abandoned):
        report_call(db, tenant, disposition=d)
    for t in (datetime(2026, 11, 12, 10), datetime(2026, 11, 17, 7, 59), datetime(2026, 11, 17, 9)):
        report_call(db, tenant, disposition=Disposition.abandoned, started_at=t)  # 09:00 is later in the day than now
    r = run(db, scope_for(db, owner, tenant))
    assert (card(r, "total").note, card(r, "total").tone) == ("↑ 1 call on the 7 days before by this time", "neutral")
    assert (card(r, "abandoned").note, card(r, "abandoned").tone) == (
        "33% of calls · ↓ 1 call on the 7 days before by this time", "good")


def test_no_department_row_only_when_needed_and_last(db, owner, tenant):
    for dept in ("support", "support", "billing", "front_desk"):
        report_call(db, tenant, department=dept)

    def labels():
        return [row["department"] for row in run(db, scope_for(db, owner, tenant)).tables[0].rows]
    assert labels() == ["Support", "Billing", "Front desk"]  # an unknown key is humanised (R12)
    for _ in range(3):
        report_call(db, tenant, department=None)
    assert labels() == ["Support", "Billing", "Front desk", "No department"]


def test_wait_card(db, owner, tenant):
    for wait in (30, 90, None):
        report_call(db, tenant, disposition=Disposition.transferred, transfer_wait_seconds=wait)
    w = card(run(db, scope_for(db, owner, tenant)), "wait")
    assert (w.value, w.display, w.note) == (60, "1:00", "Longest 1:30")


def test_wait_card_without_waits(db, owner, tenant):
    report_call(db, tenant)
    w = card(run(db, scope_for(db, owner, tenant)), "wait")
    assert (w.value, w.display, w.note) == (None, "—", "Not recorded for these calls")


def test_peak_hours_in_the_organisations_zone(db, two_org_person, harbourline):
    for t in (datetime(2026, 11, 23, 5, 30), datetime(2026, 11, 23, 7, 10)):  # Mon 09:30 and 11:10 in Dubai
        report_call(db, harbourline, started_at=t)
    h = run(db, scope_for(db, two_org_person, harbourline),
            context(time_zone="Asia/Dubai", organisation="Harbourline Logistics")).heatmap
    assert h.rows == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    assert (h.columns, h.values[0], sum(map(sum, h.values))) == (["09:00", "10:00", "11:00"], [1, 0, 1], 2)


def test_all_organisations_use_the_contexts_zone(db, super_admin, harbourline, bluebay):
    report_call(db, harbourline, started_at=datetime(2026, 11, 23, 5, 30))
    report_call(db, bluebay, started_at=datetime(2026, 11, 23, 7, 10))
    r = run(db, scope_for(db, super_admin),
            context(organisation="All organisations", organisation_count=2))
    assert (r.heatmap.columns, r.heatmap.values[0]) == (["05:00", "06:00", "07:00"], [1, 0, 1])
    assert r.chips[-1] == "Organisation: all (2)"


def test_no_calls_gives_zeros_and_no_heatmap(db, owner, tenant):
    r = run(db, scope_for(db, owner, tenant))
    assert (card(r, "total").value, r.heatmap, r.tables[0].rows, r.bars.rows) == (0, None, [], [])
    assert r.tables[0].total["total"] == 0


def test_a_limited_member_sees_their_departments_and_one_other_row(db, staff_limited, owner, tenant):
    report_call(db, tenant, department="support")                                         # noted only (Task 2)
    report_call(db, tenant, department="billing", transfer_attempts=[SUPPORT_DECLINED])  # offered to support
    report_call(db, tenant, department=None, transfer_attempts=[SUPPORT_DECLINED])
    report_call(db, tenant, department="billing", transfer_attempts=[BILLING_ACCEPTED])  # not theirs
    report_call(db, tenant, department=None)                                             # not theirs
    limited = run(db, scope_for(db, staff_limited, tenant), context(departments=("support",)),
                  departments=["billing", "none"])                                       # a hand-edited URL
    table = limited.tables[0]
    assert [(row["department"], row["total"]) for row in table.rows] == [("Support", 1), ("Other departments", 2)]
    assert table.total["total"] == 3 and [b.label for b in limited.bars.rows] == ["Support", "Other departments"]
    assert "Departments: all (1)" in limited.chips and not any("Billing" in c for c in limited.chips)
    owner_rows = run(db, scope_for(db, owner, tenant)).tables[0].rows
    assert [(row["department"], row["total"]) for row in owner_rows] == [
        ("Billing", 2), ("Support", 1), ("No department", 2)]


def test_header(db, owner, tenant):
    r = run(db, scope_for(db, owner, tenant), context(generated_by="Sam Lee"))
    assert (r.key, r.title, r.subtitle) == ("department_summary", "Department summary", "Calls and outcomes by department")
    assert (r.period_label, r.organisation, r.generated_by, r.time_zone) == ("18–24 Nov 2026", "Test Corp", "Sam Lee", "UTC")
    assert r.chips[0] == "Date: last 7 days" and r.truncated is False


def test_never_decrypts(db, owner, tenant, mixed_calls, monkeypatch):
    seen = []
    monkeypatch.setattr(model_types, "decrypt_value", lambda token: seen.append(token) or "")  # R14
    run(db, scope_for(db, owner, tenant))
    assert seen == []


def test_100k_calls_in_under_10_seconds(db, owner, tenant):
    outcomes = list(Disposition)
    db.execute(insert(CallLog), [
        {"tenant_id": tenant.id, "caller_id": f"+9715055{i % 5000:05d}", "disposition": outcomes[i % 5],
         "duration_seconds": i % 600, "started_at": datetime(2026, 11, 18) + timedelta(seconds=6 * i),
         "department": ("billing", "support", None)[i % 3], "transfer_wait_seconds": i % 40 or None,
         "transfer_attempts": [], "transfer_warm": False, "is_test": False}
        for i in range(100_000)])
    db.commit()
    started = time.monotonic()
    r = run(db, scope_for(db, owner, tenant))
    # 10 seconds on a developer machine; CI runners are shared and slower, so CI sets a wider budget.
    budget = float(os.environ.get("KEEVAH_PERF_BUDGET_SECONDS", "10"))
    assert time.monotonic() - started < budget and card(r, "total").value == 100_000


def test_averages_leave_out_blocked_calls(db, owner, tenant):
    report_call(db, tenant, department="billing", duration_seconds=60, transfer_wait_seconds=10)
    report_call(db, tenant, department="billing", duration_seconds=121)
    report_call(db, tenant, department="billing", disposition=Disposition.blocked, duration_seconds=3,
                transfer_wait_seconds=500)
    table = run(db, scope_for(db, owner, tenant)).tables[0]
    assert (table.rows[0]["average_seconds"], table.rows[0]["average_wait"], table.rows[0]["blocked"]) == (91, 10, 1)
    assert (table.total["average_seconds"], table.total["average_wait"]) == (91, 10)  # 90.5 rounds up, as the screen


def test_more_abandoned_than_before_is_bad(db, owner, tenant):
    report_call(db, tenant, disposition=Disposition.abandoned)
    a = card(run(db, scope_for(db, owner, tenant)), "abandoned")
    assert (a.note, a.tone) == ("100% of calls · ↑ 1 call on the 7 days before by this time", "bad")


def test_no_calls_gives_no_shares(db, owner, tenant):
    r = run(db, scope_for(db, owner, tenant))
    assert [c.note for c in r.cards] == ["Same as the 7 days before by this time", None, None, "0 not returned",
                                         "Same as the 7 days before by this time", "Not recorded for these calls"]
    assert r.tables[0].total["put_through_rate"] is None and r.tables[0].total["average_seconds"] is None
