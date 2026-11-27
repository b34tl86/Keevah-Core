import ast
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError
from pydantic_core import PydanticSerializationError

from backend.models import CallLog, Disposition
from backend.schemas.reports import ReportFilters
from backend.services.call_service import CallLogFilters, list_call_logs
from backend.services.reports.filters import (
    NUMBER_CHUNK, change_note, compared_with, department_label, duration_text, filter_chips, mask_number,
    number_text, offset_segments, percent_text, report_query, resolve_period, scoped_filters, NOBODY)
from tests.report_helpers import (
    END, NOW, START, SUPPORT_ACCEPTED, TODAY, context, freeze, report_call, scope_for)

NOW_UTC = NOW.replace(tzinfo=None)


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    freeze(monkeypatch)


@pytest.fixture
def calls(db, tenant, bluebay):
    def c(**kw):
        return report_call(db, tenant, **kw)
    return {
        "a": c(department="billing", duration_seconds=30, caller_id="+971505550101", after_hours=False),
        "b": c(department="support", disposition=Disposition.transferred, duration_seconds=200,
               caller_id="+971505550202", staff_match="recognised", put_through_to="Sam Lee", transfer_warm=True,
               after_hours=True, transfer_attempts=[SUPPORT_ACCEPTED]),
        "c": c(disposition=Disposition.voicemail, duration_seconds=90, caller_id="+447700900123",
               returned_at=datetime(2026, 11, 21), needs_attention=True),
        "d": c(disposition=Disposition.voicemail, duration_seconds=90, flagged=True),
        "e": c(department="billing", disposition=Disposition.abandoned, duration_seconds=5, caller_id="anonymous",
               spam_reason="no_speech"),
        "f": c(department="billing", disposition=Disposition.blocked, duration_seconds=0),
        "t": c(department="billing", is_test=True),
        "old": c(department="billing", started_at=datetime(2026, 11, 1)),
        "x": report_call(db, bluebay),
    }


def ids(db, scope, filters):
    return set(db.scalars(report_query(scope, filters, START, END, [CallLog.id], zone="UTC")))


def chips(ctx=None, **kw):
    f = ReportFilters(**kw)
    return filter_chips(f, resolve_period(f, "UTC", TODAY), ctx or context())


# --- periods
def test_today_in_dubai_starts_at_local_midnight_and_compares_with_the_day_before_by_this_time():
    p = resolve_period(ReportFilters(range="today"), "Asia/Dubai", TODAY)
    assert (p.first_day, p.last_day, p.to_today) == (TODAY, TODAY, True)
    assert (p.start, p.end) == (datetime(2026, 11, 23, 20), datetime(2026, 11, 24, 20))
    assert (p.prev_start, p.prev_end) == (datetime(2026, 11, 22, 20), datetime(2026, 11, 23, 8))  # 12:00 local
    assert p.label == "24 Nov 2026"


@pytest.mark.parametrize("range_, first, last, label", [
    ("today", TODAY, TODAY, "24 Nov 2026"),
    ("yesterday", date(2026, 11, 23), date(2026, 11, 23), "23 Nov 2026"),
    ("last_7_days", date(2026, 11, 18), TODAY, "18–24 Nov 2026"),
    ("last_30_days", date(2026, 10, 26), TODAY, "26 Oct – 24 Nov 2026"),
    ("this_month", date(2026, 11, 1), TODAY, "1–24 Nov 2026"),
    ("last_month", date(2026, 10, 1), date(2026, 10, 31), "1–31 Oct 2026"),
])
def test_every_quick_range(range_, first, last, label):
    p = resolve_period(ReportFilters(range=range_), "UTC", TODAY)
    n = (last - first).days + 1
    assert (p.first_day, p.last_day, p.label) == (first, last, label)
    assert (p.start, p.end) == (datetime.combine(first, time()), datetime.combine(last + timedelta(days=1), time()))
    assert p.prev_start == p.start - timedelta(days=n)
    assert p.prev_end == (p.prev_start + (NOW_UTC - p.start) if last == TODAY else p.start)


def test_last_month_in_january_is_december_of_the_year_before():
    p = resolve_period(ReportFilters(range="last_month"), "UTC", date(2026, 1, 15))
    assert (p.first_day, p.last_day, p.label) == (date(2025, 12, 1), date(2025, 12, 31), "1–31 Dec 2025")
    assert (p.start, p.end, p.prev_start, p.prev_end) == (
        datetime(2025, 12, 1), datetime(2026, 1, 1), datetime(2025, 10, 31), datetime(2025, 12, 1))


def test_last_month_across_the_clock_change_in_london():
    p = resolve_period(ReportFilters(range="last_month"), "Europe/London", date(2026, 4, 10))
    assert (p.start, p.end) == (datetime(2026, 3, 1, 0), datetime(2026, 3, 31, 23))


@pytest.mark.parametrize("first, last, label", [
    (date(2026, 10, 28), date(2026, 11, 3), "28 Oct – 3 Nov 2026"),
    (date(2026, 12, 28), date(2027, 1, 3), "28 Dec 2026 – 3 Jan 2027"),  # future dates are allowed: no calls
])
def test_custom_range_labels(first, last, label):
    f = ReportFilters(range="custom", date_from=first, date_to=last)
    assert resolve_period(f, "UTC", TODAY).label == label


def test_compared_with():
    def p(range_):
        return resolve_period(ReportFilters(range=range_), "UTC", TODAY)
    assert [compared_with(p(r)) for r in ("today", "yesterday", "last_7_days", "last_month")] == [
        "the day before by this time", "the day before", "the 7 days before by this time", "the 31 days before"]


@pytest.mark.parametrize("kwargs, message", [
    ({"range": "custom", "date_to": date(2026, 1, 3)}, "Choose the first day too."),
    ({"range": "custom", "date_from": date(2026, 1, 3)}, "Choose the last day too."),
    ({"range": "custom", "date_from": date(2026, 1, 3), "date_to": date(2026, 1, 2)},
     "The last day can't be before the first."),
    ({"range": "custom", "date_from": date(2025, 1, 1), "date_to": date(2026, 1, 2)}, "Choose at most 366 days."),
    ({"range": "custom", "date_from": date(1, 1, 1), "date_to": date(1, 1, 2)}, "Choose dates from 2000 to 2099."),
    ({"range": "custom", "date_from": date(9999, 12, 30), "date_to": date(9999, 12, 31)},
     "Choose dates from 2000 to 2099."),
    ({"range": "custom", "date_from": date(1999, 12, 31), "date_to": date(2000, 1, 1)}, "Choose dates from 2000 to 2099."),
    ({"range": "custom", "date_from": date(2099, 12, 31), "date_to": date(2100, 1, 1)}, "Choose dates from 2000 to 2099."),
    ({"min_seconds": 120, "max_seconds": 60}, "The longest can't be shorter than the shortest."),
    ({"surprise": 1}, "Extra inputs are not permitted"),
])
def test_filters_refuse_what_cant_be_shown(kwargs, message):
    with pytest.raises(ValidationError, match=re.escape(message)):
        ReportFilters(**kwargs)


# --- the query
@pytest.mark.parametrize("kwargs, expected", [
    ({}, "abcdef"),
    ({"include_test": True}, "abcdeft"),
    ({"departments": ["billing"]}, "aef"),
    ({"departments": ["none"]}, "cd"),
    ({"departments": ["support", "none"]}, "bcd"),
    ({"people": ["Sam Lee"]}, "b"),
    ({"outcomes": ["voicemail", "abandoned"]}, "cde"),
    ({"caller_number": "+971 50 555 0101"}, "a"),                    # exact, compacted like the call log
    ({"caller_number": "+97150555", "caller_match": "starts_with"}, "ab"),
    ({"caller_number": "+971 50", "caller_match": "starts_with"}, "ab"),
    ({"caller_number": "50555", "caller_match": "starts_with"}, ""),  # starts with, not contains
    ({"caller_number": "%", "caller_match": "starts_with"}, ""),      # LIKE wildcards are escaped
    ({"callers": "staff"}, "b"),
    ({"callers": "outside"}, "acdef"),
    ({"hours": "business"}, "acdef"),                                 # not after hours: False or unknown
    ({"hours": "after"}, "b"),
    ({"returned": "returned"}, "c"),
    ({"returned": "not_returned"}, "d"),                              # only messages can be returned
    ({"min_seconds": 60}, "bcd"),
    ({"max_seconds": 60}, "aef"),
    ({"min_seconds": 60, "max_seconds": 100}, "cd"),
    ({"needs_attention": True}, "c"),
    ({"flagged": True}, "d"),
    ({"spam": True}, "e"),
])
def test_each_filter(db, owner, tenant, calls, kwargs, expected):
    assert ids(db, scope_for(db, owner, tenant), ReportFilters(**kwargs)) == {calls[n].id for n in expected}


def test_a_department_limited_member_sees_only_their_departments(db, staff_limited, tenant, calls):
    assert ids(db, scope_for(db, staff_limited, tenant), ReportFilters()) == {calls["b"].id}


def test_a_limited_member_asking_for_other_departments_is_narrowed_to_theirs(db, staff_limited, tenant, calls):
    scope = scope_for(db, staff_limited, tenant)
    assert scoped_filters(ReportFilters(departments=["billing", "none"]), scope, {}).departments == []
    assert scoped_filters(ReportFilters(departments=["billing", "support"]), scope, {}).departments == ["support"]
    for asked in (["billing", "none"], ["billing"], ["billing", "support"]):
        assert ids(db, scope, ReportFilters(departments=asked)) == {calls["b"].id}


def test_a_members_tenant_id_filter_never_widens_their_scope(db, owner, tenant, bluebay, calls):
    assert ids(db, scope_for(db, owner, tenant), ReportFilters(tenant_id=bluebay.id)) == \
        {calls[n].id for n in "abcdef"}


def test_super_admin_all_organisations_and_one(db, super_admin, tenant, bluebay, calls):
    assert ids(db, scope_for(db, super_admin), ReportFilters()) == {calls[n].id for n in [*"abcdef", "x"]}
    assert ids(db, scope_for(db, super_admin, bluebay), ReportFilters()) == {calls["x"].id}


def test_only_the_columns_asked_for_are_selected(owner, db, tenant):
    sql = str(report_query(scope_for(db, owner, tenant), ReportFilters(), START, END,
                           [CallLog.id, CallLog.disposition], zone="UTC").compile())
    assert not {"ai_summary", "action_items", "voicemail_message", "attention_reason"} & set(re.findall(r"\w+", sql))


# --- chips (R8)
def test_the_default_chips():
    assert chips() == ["Date: last 7 days", "Departments: all (2)", "Person: any", "Excludes test calls"]


def test_every_chip_in_order():
    assert chips(
        context(organisation_count=3), range="custom", date_from=date(2026, 10, 28), date_to=date(2026, 11, 3),
        hours="after", departments=["billing", "none"], people=["Ann Lee", "Bob Ray"],
        outcomes=["transferred", "voicemail"], caller_number="+9715", caller_match="starts_with", callers="outside",
        include_test=True, returned="not_returned", min_seconds=60, max_seconds=300, needs_attention=True,
        flagged=True, spam=True, mask_numbers=True,
    ) == ["Date: 28 Oct – 3 Nov 2026", "After hours only", "Departments: Billing, No department",
          "People: Ann Lee, Bob Ray", "Outcomes: Put through, Message taken", "Caller number starts with •••715",
          "Outside callers only", "Includes test calls", "Messages: not returned", "Call length: 1:00–5:00",
          "Needs attention", "Asked for instructions", "Likely spam", "Caller numbers masked",
          "Organisation: all (3)"]


@pytest.mark.parametrize("ctx, kwargs, chip", [
    (None, {"range": "today"}, "Date: today"),
    (None, {"range": "custom", "date_from": date(2026, 11, 18), "date_to": TODAY}, "Date: 18–24 Nov 2026"),
    (None, {"hours": "business"}, "Business hours only"),
    (None, {"departments": ["front_desk"]}, "Departments: Front desk"),
    (context(departments=()), {}, "Departments: all"),
    (None, {"people": ["Ann Lee"]}, "Person: Ann Lee"),
    (None, {"caller_number": "+971501234567"}, "Caller number: +971501234567"),
    (None, {"caller_number": "+971501234567", "mask_numbers": True}, "Caller number: •••567"),
    (None, {"callers": "staff"}, "Staff only"),
    (None, {"returned": "returned"}, "Messages: returned"),
    (None, {"min_seconds": 60}, "Call length: at least 1:00"),
    (None, {"max_seconds": 300}, "Call length: at most 5:00"),
    (context(organisation="Harbourline Logistics", organisation_count=4), {"tenant_id": 5},
     "Organisation: Harbourline Logistics"),
])
def test_each_chip(ctx, kwargs, chip):
    assert chip in chips(ctx, **kwargs)


# --- text
def test_mask_number():
    assert [mask_number(n) for n in ("+971505550101", "+971 50 555 0101", "12", "anonymous", None, "")] == \
        ["•••101", "•••101", "•••12", "anonymous", None, ""]


def test_mask_number_masks_any_value_with_digits():
    """A callback number is free text: whatever digits it holds, in any script, are a number to hide, as on screen."""
    assert [mask_number(n) for n in ("050.123.4567", "0501234567 ext 12", "+971501234567 (mobile)", "٠٥٠١٢٣٤٥٦٧")] == \
        ["•••567", "•••712", "•••567", "•••٥٦٧"]
    assert mask_number("x²³") == "x²³"  # superscripts aren't decimal digits, here or on screen (\p{Nd})


def test_text_helpers():
    assert [duration_text(s) for s in (14, 222, 3725, 0, None)] == ["0:14", "3:42", "1:02:05", "0:00", "—"]
    assert (percent_text(0.333), percent_text(None), number_text(1234)) == ("33%", "—", "1,234")
    assert [department_label(k) for k in ("none", "ext 1999", "front_desk")] == ["No department", "ext 1999", "Front desk"]
    against = "the 7 days before"
    assert [change_note(now, before, "call", against) for now, before in ((12, 10), (3, 2), (2, 5), (4, 4), (5, 0))] == [
        ("↑ 20% on the 7 days before", 1), ("↑ 1 call on the 7 days before", 1),
        ("↓ 3 calls on the 7 days before", -1), ("Same as the 7 days before", 0),
        ("↑ 5 calls on the 7 days before", 1)]


# --- beyond the brief: what later tasks rely on
def test_department_cell(db, owner, staff_limited, tenant):
    from backend.services.reports.filters import department_cell
    full, limited, ctx = scope_for(db, owner, tenant), scope_for(db, staff_limited, tenant), context()
    assert [department_cell(k, full, ctx) for k in ("billing", "front_desk", None)] == \
        ["Billing", "Front desk", "No department"]
    assert [department_cell(k, limited, ctx) for k in ("support", "billing", None)] == \
        ["Support", "Other departments", "Other departments"]


def test_a_full_scope_keeps_every_department_asked_for(db, owner, tenant):
    f = ReportFilters(departments=["support", "none", "billing"])
    assert scoped_filters(f, scope_for(db, owner, tenant), {}).departments == ["support", "none", "billing"]


def test_chips_keep_the_order_asked_in():
    assert "Departments: Support, Billing" in chips(departments=["support", "billing"])
    assert "Outcomes: Message taken, Put through" in chips(outcomes=["voicemail", "transferred"])


@pytest.mark.parametrize("kwargs", [
    {"min_seconds": 86401}, {"max_seconds": 86401}, {"min_seconds": -1}, {"tenant_id": 0},
    {"departments": ["x" * 65]}, {"people": ["x" * 121]}, {"departments": ["a"] * 51},
    {"caller_number": "1" * 65}, {"outcomes": ["missed"]}, {"departments": [""]}, {"people": [""]},
])
def test_filters_refuse_out_of_bounds_values(kwargs):
    with pytest.raises(ValidationError):
        ReportFilters(**kwargs)


def test_a_blank_caller_number_is_no_filter_and_dates_count_only_for_custom():
    assert ReportFilters(caller_number="  ").caller_number is None
    assert ReportFilters(caller_number=" +9715 ").caller_number == "+9715"
    assert ReportFilters(date_from=date(2026, 1, 3)).range == "last_7_days"  # no "Choose the last day too."


@pytest.mark.parametrize("kwargs", [{"page": 0}, {"page": 1_000_001}, {"page_size": 0}, {"page_size": 201},
                                    {"sort": "x" * 41}, {"x": 1}])
def test_report_request_bounds(kwargs):
    from backend.schemas.reports import ReportRequest
    with pytest.raises(ValidationError):
        ReportRequest(**kwargs)


def test_a_custom_range_through_today_compares_by_this_time():
    p = resolve_period(ReportFilters(range="custom", date_from=date(2026, 11, 20), date_to=date(2026, 11, 30)),
                       "UTC", TODAY)
    assert p.to_today and compared_with(p) == "the 11 days before by this time"
    assert p.prev_end == p.prev_start + (NOW_UTC - p.start)


@pytest.mark.parametrize("kwargs, chip", [
    ({"caller_number": "+9715", "caller_match": "starts_with"}, "Caller number starts with +9715"),
    ({"caller_number": "+9715", "caller_match": "starts_with", "mask_numbers": True},
     "Caller number starts with •••715"),
    ({"caller_number": "anonymous", "mask_numbers": True}, "Caller number: anonymous"),
])
def test_a_masked_report_never_shows_the_caller_number_in_its_chip(kwargs, chip):
    assert chip in chips(**kwargs)


PEOPLE = {"Omar Haddad": "support", "Sara Ali": "billing", "Lina Park": None}


def test_scoped_filters_keeps_only_people_in_the_viewers_departments(db, owner, staff_limited, tenant):
    asked = ReportFilters(people=["Sara Ali", "Omar Haddad", "Lina Park", "Nobody Listed"])
    limited, full = scope_for(db, staff_limited, tenant), scope_for(db, owner, tenant)
    assert scoped_filters(asked, limited, PEOPLE).people == ["Omar Haddad"]
    assert scoped_filters(asked, full, PEOPLE).people == asked.people  # full access: as asked
    assert scoped_filters(asked, limited, {}).people == [NOBODY]  # no directory: nobody, never everybody
    assert scoped_filters(ReportFilters(people=["Sara Ali"]), limited, PEOPLE).people == [NOBODY]
    assert scoped_filters(ReportFilters(), limited, PEOPLE).people == []  # nobody asked for: any of theirs


# --- the new filters (Project 4)
def ids_in(db, scope, filters, start, end, zone):
    return set(db.scalars(report_query(scope, filters, start, end, [CallLog.id], zone=zone)))


def test_new_filters_refuse_bad_values():
    for bad in ({"caller_name": "a"}, {"caller_company": "x" * 101}, {"time_from": "24:00", "time_to": "01:00"},
                {"time_from": "9:00", "time_to": "10:00"}, {"time_from": "09:00"}, {"time_to": "09:00"},
                {"time_from": "09:00", "time_to": "09:00"}, {"period_by": "year"},
                {"min_wait_seconds": 60, "max_wait_seconds": 10}, {"number_list": ["1"] * 5001}):
        with pytest.raises(ValidationError):
            ReportFilters(**bad)
    assert ReportFilters(caller_name="  ").caller_name is None


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"min_wait_seconds": 60, "max_wait_seconds": 10}, "The longest wait can't be shorter than the shortest."),
    ({"time_from": "09:00"}, "Choose the end time too."),
    ({"time_to": "09:00"}, "Choose the start time too."),
    ({"time_from": "09:00", "time_to": "09:00"}, "Choose a different end time."),
    ({"number_list": ["1"] * 5001}, "A list can have up to 5,000 numbers."),
])
def test_new_filters_say_why(kwargs, message):
    with pytest.raises(ValidationError, match=re.escape(message)):
        ReportFilters(**kwargs)


def test_text_search_length_bounds():
    assert ReportFilters(caller_name="Sa").caller_name == "Sa"
    assert ReportFilters(caller_reference="x" * 100).caller_reference == "x" * 100
    assert ReportFilters(caller_company="  Globex ").caller_company == "Globex"


def test_the_number_list_is_never_in_a_dump():
    """An empty list never shows; a set one makes the dump fail (Task 3's guard), never silently drops it."""
    assert "number_list" not in ReportFilters().model_dump()
    f = ReportFilters(number_list=["+971501234567"])
    assert f.number_list == ["+971501234567"]
    with pytest.raises(PydanticSerializationError):
        f.model_dump()


def test_text_filters_match_the_call_log_and_escape_wildcards(db, owner, tenant):
    for name, company, ref in (("Sam 50% Ltd", "A_B", "INV-10"), ("Samuel", "AxB", "inv-1099"), ("Ann", None, None)):
        report_call(db, tenant, caller_name=name, caller_company=company, reference_number=ref)
    scope = scope_for(db, owner, tenant)
    for report, log in (({"caller_name": "50%"}, {"caller_name": "50%"}),
                        ({"caller_company": "A_B"}, {"caller_company": "A_B"}),
                        ({"caller_reference": "INV-10"}, {"reference_number": "INV-10"}),
                        ({"caller_name": "sam"}, {"caller_name": "sam"})):
        _, listed = list_call_logs(db, scope, CallLogFilters(date_from=date(2026, 11, 18), date_to=date(2026, 11, 24),
                                                             **log), 1, 1)
        assert len(ids_in(db, scope, ReportFilters(**report), START, END, "UTC")) == listed
    assert len(ids_in(db, scope, ReportFilters(caller_name="50%"), START, END, "UTC")) == 1  # % is a character
    assert len(ids_in(db, scope, ReportFilters(caller_company="A_B"), START, END, "UTC")) == 1  # _ is a character
    assert len(ids_in(db, scope, ReportFilters(caller_reference="INV-10"), START, END, "UTC")) == 2  # contains


def test_wait_range(db, owner, tenant):
    waits = {w: report_call(db, tenant, transfer_wait_seconds=w).id for w in (5, 30, 90)}
    report_call(db, tenant)  # never waited: no wait filter matches it
    scope = scope_for(db, owner, tenant)
    assert ids_in(db, scope, ReportFilters(min_wait_seconds=10, max_wait_seconds=60), START, END, "UTC") == {waits[30]}
    assert ids_in(db, scope, ReportFilters(min_wait_seconds=30), START, END, "UTC") == {waits[30], waits[90]}


def test_offset_segments_split_at_the_clock_change():
    london = ZoneInfo("Europe/London")  # BST ends 01:00 UTC on Sun 25 Oct 2026
    assert offset_segments(datetime(2026, 10, 23, 23), datetime(2026, 10, 27), london) == [
        (datetime(2026, 10, 23, 23), datetime(2026, 10, 25, 1), 60), (datetime(2026, 10, 25, 1), datetime(2026, 10, 27), 0)]
    assert offset_segments(datetime(2026, 11, 1), datetime(2026, 11, 8), ZoneInfo("Asia/Dubai")) == [
        (datetime(2026, 11, 1), datetime(2026, 11, 8), 240)]


def test_offset_segments_find_a_change_between_the_hours():
    # Lord Howe moves by 30 minutes at 02:00 local on Sun 4 Oct 2026, which is 15:30 UTC on the 3rd
    segments = offset_segments(datetime(2026, 10, 1), datetime(2026, 10, 6), ZoneInfo("Australia/Lord_Howe"))
    assert segments == [(datetime(2026, 10, 1), datetime(2026, 10, 3, 15, 30), 630),
                        (datetime(2026, 10, 3, 15, 30), datetime(2026, 10, 6), 660)]


def test_offset_segments_finish_when_the_end_is_just_past_a_change():
    # Chatham's clocks go back at 14:00 UTC on Sat 4 Apr 2026; local midnight is 10:15 UTC, so the hourly steps
    # fall at :15 and the last one stops at an end with seconds: the narrowing must still close
    start, end = datetime(2026, 4, 4, 10, 15), datetime(2026, 4, 4, 14, 0, 30)
    assert offset_segments(start, end, ZoneInfo("Pacific/Chatham")) == [
        (start, datetime(2026, 4, 4, 14), 825), (datetime(2026, 4, 4, 14), end, 765)]


def test_time_of_day_window_across_dst(db, owner, tenant):
    at = lambda *t: report_call(db, tenant, started_at=datetime(*t)).id
    inside = {at(2026, 10, 24, 8, 30), at(2026, 10, 26, 9, 30)}  # 09:30 BST, 09:30 GMT
    at(2026, 10, 24, 9, 30), at(2026, 10, 26, 8, 30)  # 10:30 BST, 08:30 GMT: outside
    f = ReportFilters(range="custom", date_from=date(2026, 10, 24), date_to=date(2026, 10, 26), time_from="09:00",
                      time_to="10:00")
    p = resolve_period(f, "Europe/London", date(2026, 10, 27))
    assert ids_in(db, scope_for(db, owner, tenant), f, p.start, p.end, "Europe/London") == inside


def test_overnight_window(db, owner, tenant):
    at = lambda h, m=0: report_call(db, tenant, started_at=datetime(2026, 11, 20, h, m)).id
    inside = {at(23, 30), at(1, 30)}
    at(12), at(6)  # 06:00 is the end: not included
    f = ReportFilters(time_from="22:00", time_to="06:00")
    assert ids_in(db, scope_for(db, owner, tenant), f, START, END, "UTC") == inside


def test_number_list_uses_exact_chunked_in(db, owner, tenant):
    numbers = [f"+97150{i:07}" for i in range(1_200)]
    query = report_query(scope_for(db, owner, tenant), ReportFilters(number_list=numbers), START, END, [CallLog.id],
                         zone="UTC")
    sql = str(query.compile(compile_kwargs={"literal_binds": True}))
    assert NUMBER_CHUNK == 500 and sql.count("caller_e164 IN") == 3  # 500 + 500 + 200: no IN holds more than 500
    assert "LIKE" not in sql.split("WHERE", 1)[1]  # exact matches on the indexed column, never a pattern


def test_number_list_matches_the_standard_number(db, owner, tenant):
    listed = report_call(db, tenant, caller_e164="+971501234567").id
    report_call(db, tenant, caller_e164="+971509999999")
    f = ReportFilters(number_list=["+971501234567"])
    assert ids_in(db, scope_for(db, owner, tenant), f, START, END, "UTC") == {listed}


def test_where_adds_clauses(db, owner, tenant):
    kept = report_call(db, tenant, duration_seconds=10).id
    report_call(db, tenant, duration_seconds=20)
    query = report_query(scope_for(db, owner, tenant), ReportFilters(), START, END, [CallLog.id], zone="UTC",
                         where=[CallLog.duration_seconds < 15])
    assert set(db.scalars(query)) == {kept}


def test_every_new_chip_in_order():
    assert chips(caller_name="Sam", caller_company="Globex", caller_reference="INV-10", min_wait_seconds=10,
                 max_wait_seconds=60, time_from="22:00", time_to="06:00", number_list=["+971501234567"]) == [
        "Date: last 7 days", "Time of day: 22:00–06:00", "Departments: all (2)", "Person: any",
        "Caller numbers: list of 1", "Caller name contains Sam", "Company contains Globex",
        "Reference contains INV-10", "Excludes test calls", "Wait: 0:10–1:00"]
    assert "Wait: at least 0:10" in chips(min_wait_seconds=10) and "Wait: at most 1:00" in chips(max_wait_seconds=60)
    assert not [c for c in chips(period_by="week") if c.startswith("Totals by")]  # Period summary adds its own


def test_new_chips_sit_between_the_old_ones():
    assert chips(hours="business", time_from="09:00", time_to="12:00", caller_number="+9715", caller_reference="IN",
                 callers="staff", min_seconds=5, min_wait_seconds=10, needs_attention=True) == [
        "Date: last 7 days", "Business hours only", "Time of day: 09:00–12:00", "Departments: all (2)",
        "Person: any", "Caller number: +9715", "Reference contains IN", "Staff only", "Excludes test calls",
        "Call length: at least 0:05", "Wait: at least 0:10", "Needs attention"]


RAW = {"text", "literal_column", "exec_driver_sql"}
# Project 2's write lock is the one exception: a constant statement, never query text built from input (INJ-4).
LOCK = ("exports.py", "exec_driver_sql", "BEGIN IMMEDIATE")


def _the_lock(path, node):
    return (path.name == LOCK[0] and isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == LOCK[1] and not node.keywords and len(node.args) == 1
            and isinstance(node.args[0], ast.Constant) and node.args[0].value == LOCK[2])


def test_reports_package_never_imports_raw_sql():
    locks = 0
    for path in Path("backend/services/reports").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        allowed = {id(node.func) for node in ast.walk(tree) if _the_lock(path, node)}
        locks += len(allowed)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("sqlalchemy"):
                assert not RAW & {a.name for a in node.names}, path
            if isinstance(node, ast.Import):  # `import sqlalchemy as sa` and then sa.text(...)
                assert not [a for a in node.names if a.name.startswith("sqlalchemy")], path
            assert not (isinstance(node, ast.Attribute) and node.attr in RAW and id(node) not in allowed), \
                (path, node.attr)
            # `text` is a common local name (exporters.py); the other two never are
            assert not (isinstance(node, ast.Name) and node.id in RAW - {"text"}), (path, node.id)
    assert locks == 1  # exactly the one lock, in exports.py
