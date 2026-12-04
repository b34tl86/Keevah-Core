import pickle
from datetime import date, datetime
from itertools import pairwise

import pytest
from sqlalchemy import event

from backend.models import MemberRole
from backend.permissions import Cap
from backend.schemas.report_builder import CustomDefinition
from backend.schemas.reports import ReportFilters
from backend.services import caller_numbers
from backend.services.call_service import CallLogFilters, list_call_logs
from backend.services.reports import custom
from backend.services.reports.fields import FIELDS
from backend.services.reports.filters import resolve_period, scoped_filters
from backend.services.reports.refusals import ONE_ORGANISATION, CallerGroupRefused, CustomRefused, Refused
from tests.conftest import make_member
from tests.report_helpers import context, freeze, report_call, scope_for
from tests.test_roles import custom_role


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    freeze(monkeypatch)
    monkeypatch.setattr(caller_numbers, "ready", lambda db: True)


COLS = ("duration_seconds", "transfer_wait_seconds", "flagged")


def groups(db, scope, group_by, ctx=None, cols=COLS, date_format="yyyy-mm-dd", **filters):
    """[(label, totals)] in group order, empty groups dropped unless the plan keeps them; and the overall total."""
    ctx = ctx or context()
    d = CustomDefinition(columns=[{"field": c} for c in cols], group_by=group_by, layout="summary",
                         date_format=date_format)
    f = scoped_filters(ReportFilters(**filters), scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    plan = custom.group_plan(db, scope, f, period, ctx, d)
    aggs = custom.aggregates([FIELDS[c] for c in cols])
    totals = custom.group_totals(db, scope, f, period, plan, aggs, zone=ctx.time_zone)
    empty = {"calls": 0, **{k: None for k, _ in aggs}}
    out = [(g.label, totals.get(g.index, empty)) for g in plan.groups if plan.keep_empty or g.index in totals]
    return out, custom.overall_total(db, scope, f, period, aggs, zone=ctx.time_zone)


def summary(db, scope, group_by, ctx=None, cols=COLS, **filters):
    out, total = groups(db, scope, group_by, ctx, cols, **filters)
    return dict(out), total


def test_group_subtotals_sum_to_total_and_the_call_log(db, owner, tenant):
    for dep, person, secs in (("billing", "Sam Lee", 60), (None, None, 30), ("support", "Ana Diaz", 90),
                              ("billing", None, 15)):
        report_call(db, tenant, department=dep, put_through_to=person, duration_seconds=secs)
    report_call(db, tenant, is_test=True)  # 90 s, no department, no person; the call log lists test calls too
    scope = scope_for(db, owner, tenant)
    _, listed = list_call_logs(db, scope, CallLogFilters(date_from=date(2026, 11, 18), date_to=date(2026, 11, 24)),
                               1, 1)
    for by in ("department", "person", "outcome", "day", "caller"):
        rows, total = summary(db, scope, by, include_test=True)
        assert sum(r["calls"] for r in rows.values()) == total["calls"] == listed == 5, by
        assert sum(r["duration_seconds"] or 0 for r in rows.values()) == total["duration_seconds"] == 285
    rows, total = summary(db, scope, "department")  # the default leaves test calls out
    assert total["calls"] == 4 and rows["No department"]["calls"] == 1 and rows["Billing"]["calls"] == 2
    rows, _ = summary(db, scope, "person")
    assert rows["No one by name"]["calls"] == 2  # filters.NO_ONE, as Put through says it (F8)


def test_empty_numbers_stay_empty_in_subtotals(db, owner, tenant):
    report_call(db, tenant, department="billing")  # transfer_wait_seconds is NULL
    rows, total = summary(db, scope_for(db, owner, tenant), "department")
    assert rows["Billing"]["transfer_wait_seconds"] is None and total["transfer_wait_seconds"] is None
    assert rows["Billing"]["flagged"] == 0  # a count of Yes is a real 0
    _, none = summary(db, scope_for(db, owner, tenant), "department", outcomes=["blocked"])
    assert none == {"calls": 0, "duration_seconds": None, "transfer_wait_seconds": None, "flagged": 0}  # M2


def test_spam_counts_as_a_yes(db, owner, tenant):
    report_call(db, tenant, spam_reason="robocall")
    report_call(db, tenant)
    rows, total = summary(db, scope_for(db, owner, tenant), "outcome", cols=("spam",))
    assert rows["Answered by Keeva"] == {"calls": 2, "spam": 1} and total == {"calls": 2, "spam": 1}


def test_builder_group_by_department_limited_shows_other(db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    report_call(db, tenant, department="support")
    report_call(db, tenant, department="billing", transfer_attempts=[
        {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}])
    report_call(db, tenant, department=None, transfer_attempts=[
        {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}])
    rows, total = summary(db, scope_for(db, lead, tenant), "department", ctx=context(departments=("support",)))
    # department_cell's rule: a call about no department is "Other departments" to a limited viewer
    assert list(rows) == ["Support", "Other departments"] and total["calls"] == 3
    assert rows["Other departments"]["calls"] == 2


def test_builder_group_by_person_limited_shows_other(db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    ppl = {"Omar Haddad": "support", "Sara Ali": "billing"}
    for person in ("Omar Haddad", "Sara Ali", None):
        report_call(db, tenant, department="support", put_through_to=person)
    report_call(db, tenant, department="billing", put_through_to="Omar Haddad", transfer_attempts=[
        {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}])  # not in view
    report_call(db, tenant, department=None, put_through_to="Omar Haddad", transfer_attempts=[
        {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}])  # none: not in view
    ctx = context(departments=("support",), people_departments=ppl)
    rows, total = summary(db, scope_for(db, lead, tenant), "person", ctx=ctx)
    # F8: filters.person_cell's rule. A call in view names its person (Sara Ali too, as Put through does).
    assert list(rows) == ["Omar Haddad", "Sara Ali", "No one by name", "Other departments"]
    assert [r["calls"] for r in rows.values()] == [1, 1, 1, 2] and total["calls"] == 5



def test_a_name_only_on_calls_out_of_view_is_never_a_group(db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
    report_call(db, tenant, department="support", put_through_to="Omar Haddad")
    report_call(db, tenant, department="billing", put_through_to="Lina Park", transfer_attempts=[
        {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}])  # in scope, not in view
    ctx = context(departments=("support",), people_departments={"Omar Haddad": "support", "Lina Park": "billing"})
    scope = scope_for(db, lead, tenant)
    f = scoped_filters(ReportFilters(), scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    d = CustomDefinition(columns=[{"field": "duration_seconds"}], group_by="person", layout="summary")
    labels = [g.label for g in custom.group_plan(db, scope, f, period, ctx, d).groups]
    assert "Omar Haddad" in labels and "Lina Park" not in labels  # the values query reads only calls in view


def test_masked_group_by_caller_keeps_same_suffix_callers_apart(db, owner, tenant):
    for number, n in (("+971505550101", 2), ("+971509990101", 1)):
        for _ in range(n):
            report_call(db, tenant, caller_id=number, caller_e164=number)
    out, _ = groups(db, scope_for(db, owner, tenant), "caller", mask_numbers=True)
    assert [(label, t["calls"]) for label, t in out] == [("•••101", 2), ("•••101", 1)]


def test_caller_groups_order_by_calls_not_number(db, owner, tenant):
    # Neither ascending nor descending number order gives the expected order (PDI-5b: never by number).
    for number, hour in (("+15550000005", 10), ("+15550000005", 11), ("+15550000009", 8), ("+15550000001", 9),
                         ("+15550000003", 12), ("+15550000002", 12)):
        report_call(db, tenant, caller_e164=number, started_at=datetime(2026, 11, 20, hour))
    rows, _ = summary(db, scope_for(db, owner, tenant), "caller")
    # 2 calls; then first call 08:00, 09:00; then, both first at 12:00, the earlier call's id
    assert list(rows) == ["+15550000005", "+15550000009", "+15550000001", "+15550000003", "+15550000002"]


def test_caller_groups_keep_the_top_and_other(db, owner, tenant, monkeypatch):
    monkeypatch.setattr(custom, "TOP_CALLERS", 2)
    for number, n in (("+15550000004", 3), ("+15550000001", 2), ("+15550000003", 1), ("+15550000002", 1)):
        for _ in range(n):
            report_call(db, tenant, caller_e164=number)
    report_call(db, tenant, caller_e164=None, caller_id="anonymous")
    rows, total = summary(db, scope_for(db, owner, tenant), "caller")
    assert [(k, r["calls"]) for k, r in rows.items()] == [
        ("+15550000004", 3), ("+15550000001", 2), ("Unknown", 1), ("Other callers", 2)]  # by calls, not +1, +2
    assert total["calls"] == 8


def test_caller_grouping_waits_for_caller_numbers(db, owner, tenant, monkeypatch):
    monkeypatch.setattr(caller_numbers, "ready", lambda db: False)
    with pytest.raises(custom.CallerNumbersNotReady):
        summary(db, scope_for(db, owner, tenant), "caller")


def test_caller_grouping_needs_calls_view_and_one_organisation(db, tenant, super_admin):
    reader = make_member(db, tenant, "reader@test.com", custom_role(db, tenant, "Reader", Cap.REPORTS_VIEW))
    with pytest.raises(CallerGroupRefused, match="Grouping by caller needs access to call logs."):
        summary(db, scope_for(db, reader, tenant), "caller")
    with pytest.raises(CallerGroupRefused) as raised:
        summary(db, scope_for(db, super_admin), "caller")
    assert raised.value.detail == ONE_ORGANISATION
    # One refusal hierarchy (F4): a Refused with a 422, which survives the worker's process boundary
    assert isinstance(raised.value, Refused) and isinstance(raised.value, CustomRefused)
    again = pickle.loads(pickle.dumps(raised.value))
    assert (type(again), again.status, again.detail) == (CallerGroupRefused, 422, ONE_ORGANISATION)


def test_hour_groups_merge_the_repeated_hour_when_clocks_go_back(db, owner, tenant):
    for utc in (datetime(2026, 10, 25, 0, 30), datetime(2026, 10, 25, 1, 30)):  # 01:30 BST, then 01:30 GMT
        report_call(db, tenant, started_at=utc)
    day = {"range": "custom", "date_from": "2026-10-25", "date_to": "2026-10-25"}
    rows, total = summary(db, scope_for(db, owner, tenant), "hour", ctx=context(time_zone="Europe/London"), **day)
    assert len(rows) == 24 and rows["2026-10-25 01:00"]["calls"] == 2 and total["calls"] == 2
    assert rows["2026-10-25 00:00"]["calls"] == 0  # a date group keeps its empty buckets


def test_hour_groups_skip_the_missing_hour_when_clocks_go_forward(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 3, 29, 1, 30))  # 02:30 BST
    day = {"range": "custom", "date_from": "2026-03-29", "date_to": "2026-03-29"}
    rows, _ = summary(db, scope_for(db, owner, tenant), "hour", ctx=context(time_zone="Europe/London"), **day)
    assert len(rows) == 23 and "2026-03-29 01:00" not in rows and rows["2026-03-29 02:00"]["calls"] == 1


def test_hour_groups_on_a_half_hour_zone(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 11, 20, 4, 15))  # 09:45 in Kolkata (+05:30)
    day = {"range": "custom", "date_from": "2026-11-20", "date_to": "2026-11-20"}
    rows, _ = summary(db, scope_for(db, owner, tenant), "hour", ctx=context(time_zone="Asia/Kolkata"), **day)
    assert len(rows) == 24 and rows["2026-11-20 09:00"]["calls"] == 1


def test_a_31_day_hour_grouping_is_one_query(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 10, 31, 23, 30))
    days = {"range": "custom", "date_from": "2026-10-01", "date_to": "2026-10-31"}
    rows, total = summary(db, scope_for(db, owner, tenant), "hour", ctx=context(time_zone="Europe/London"), **days)
    assert len(rows) == 744 and total["calls"] == 1 and rows["2026-10-31 23:00"]["calls"] == 1  # 744 WHENs


def test_day_groups_follow_the_organisations_zone(db, owner, tenant):
    report_call(db, tenant, started_at=datetime(2026, 11, 20, 21, 0))  # 01:00 on the 21st in Dubai
    rows, _ = summary(db, scope_for(db, owner, tenant), "day", ctx=context(time_zone="Asia/Dubai"))
    assert rows["2026-11-21"]["calls"] == 1 and rows["2026-11-20"]["calls"] == 0
    rows, _ = summary(db, scope_for(db, owner, tenant), "week", ctx=context(time_zone="Asia/Dubai"))
    assert next(iter(rows)) == "Week of 2026-11-16"  # the Monday, though the 7 days start on the 18th


def test_month_buckets_and_date_formats():
    period = resolve_period(ReportFilters(range="custom", date_from="2026-10-15", date_to="2026-12-02"), "UTC",
                            date(2026, 11, 24))
    months = custom.local_buckets(period, "UTC", "month", "d mmm yyyy")
    assert [b.label for b in months] == ["Oct 2026", "Nov 2026", "Dec 2026"]
    assert (months[0].start, months[-1].end) == (period.start, period.end)
    assert all(a.end == b.start for a, b in pairwise(months))
    assert custom.local_buckets(period, "UTC", "month", "dd/mm/yyyy")[0].label == "10/2026"
    assert custom.local_buckets(period, "UTC", "month", "yyyy-mm-dd")[0].label == "2026-10"
    d = date(2026, 11, 24)
    assert [custom.date_text(d, f) for f in ("d mmm yyyy", "dd/mm/yyyy", "yyyy-mm-dd")] == [
        "24 Nov 2026", "24/11/2026", "2026-11-24"]
    weeks = custom.local_buckets(period, "UTC", "week", "d mmm yyyy")
    assert weeks[0].label == "Week of 12 Oct 2026" and weeks[1].label == "Week of 19 Oct 2026"


def test_grouping_is_one_grouped_query(db, owner, tenant):
    report_call(db, tenant, department="billing")
    scope = scope_for(db, owner, tenant)  # its own queries are not the report's
    seen = []
    listen = lambda conn, cur, statement, *a: seen.append(statement)
    event.listen(db.get_bind(), "before_cursor_execute", listen)
    try:
        summary(db, scope, "department")
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", listen)
    grouped = [s for s in seen if "GROUP BY" in s]
    assert len(grouped) == 1 and "CASE" in grouped[0]  # subtotals in SQL, keyed by the group index
    assert grouped[0].rstrip().endswith("GROUP BY custom_group_key")  # the CASE rendered once, GROUP BY names its label
    assert len(seen) <= 3  # the values, the subtotals, the independent total
