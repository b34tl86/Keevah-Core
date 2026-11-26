from datetime import date, datetime, timedelta
from types import SimpleNamespace

from backend.schemas.reports import ReportFilters
from backend.services.reports.schedules import latest_due, next_run, period_for, range_problem


def S(every, at, weekday=0, monthday=1, next_run_at=None):
    return SimpleNamespace(every=every, at=at, weekday=weekday, monthday=monthday, next_run_at=next_run_at)


def T(zone):
    return SimpleNamespace(time_zone=zone)


LONDON = T("Europe/London")


def test_next_run_daily_weekly_monthly_in_the_tenant_zone():
    dubai = T("Asia/Dubai")
    assert next_run(S("day", "08:00"), dubai, datetime(2026, 11, 24, 3, 59)) == datetime(2026, 11, 24, 4, 0)
    assert next_run(S("day", "08:00"), dubai, datetime(2026, 11, 24, 4, 0)) == datetime(2026, 11, 25, 4, 0)
    assert next_run(S("week", "08:00", weekday=0), dubai, datetime(2026, 11, 26)) == datetime(2026, 11, 30, 4, 0)
    assert next_run(S("month", "08:00", monthday=28), dubai, datetime(2026, 11, 28, 5)) == datetime(2026, 12, 28, 4)


def test_next_run_once_across_dst_europe_london():
    s = S("day", "01:30")
    spring = next_run(s, LONDON, datetime(2026, 3, 28, 2, 0))
    assert spring == datetime(2026, 3, 29, 1, 30)            # 01:30 doesn't exist: taken as 02:30 BST
    assert next_run(s, LONDON, spring) == datetime(2026, 3, 30, 0, 30)
    autumn = next_run(s, LONDON, datetime(2026, 10, 24, 1, 0))
    assert autumn == datetime(2026, 10, 25, 0, 30)           # first of the two 01:30s (BST)
    assert next_run(s, LONDON, autumn) == datetime(2026, 10, 26, 1, 30)   # never the second 01:30 that night


def test_next_run_is_always_after():
    s = S("day", "01:30")
    for minute in range(0, 24 * 60, 10):                     # every 10 minutes around the autumn change
        after = datetime(2026, 10, 24, 12) + timedelta(minutes=minute)
        assert next_run(s, LONDON, after) > after


def test_downtime_catch_up_is_the_latest_slot_only():
    s = S("day", "08:00", next_run_at=datetime(2026, 11, 20, 4, 0))
    assert latest_due(s, T("Asia/Dubai"), datetime(2026, 11, 24, 10, 0)) == datetime(2026, 11, 24, 4, 0)


def test_latest_due_when_exactly_due_or_nothing_later_is_due():
    s = S("day", "08:00", next_run_at=datetime(2026, 11, 24, 4, 0))
    dubai = T("Asia/Dubai")
    assert latest_due(s, dubai, datetime(2026, 11, 24, 4, 0)) == datetime(2026, 11, 24, 4, 0)
    assert latest_due(s, dubai, datetime(2026, 11, 24, 5, 0)) == datetime(2026, 11, 24, 4, 0)
    assert latest_due(s, dubai, datetime(2026, 11, 25, 3, 59)) == datetime(2026, 11, 24, 4, 0)
    assert latest_due(s, dubai, datetime(2026, 11, 25, 4, 0)) == datetime(2026, 11, 25, 4, 0)


def test_missed_run_reports_intended_period():
    p = period_for(ReportFilters(range="yesterday"), T("Asia/Dubai"), datetime(2026, 11, 23, 21, 0))  # 01:00 on the 24th
    assert (p.first_day, p.last_day, p.label) == (date(2026, 11, 23), date(2026, 11, 23), "23 Nov 2026")


def test_range_rules():
    assert range_problem(ReportFilters(range="custom", date_from=date(2026, 11, 1), date_to=date(2026, 11, 2)), "day")
    assert range_problem(ReportFilters(range="last_month"), "week")
    assert range_problem(ReportFilters(range="this_month"), "month") is None
    assert range_problem(ReportFilters(range="last_7_days"), "day") is None


def test_range_problem_messages():
    custom = ReportFilters(range="custom", date_from=date(2026, 11, 1), date_to=date(2026, 11, 2))
    assert range_problem(custom, "month") == "Templates with fixed dates can't be scheduled. Choose a date range like Last 7 days."
    assert range_problem(ReportFilters(range="this_month"), "day") == "A report on this month or last month can only be sent monthly."
    assert range_problem(ReportFilters(range="last_month"), "month") is None


def test_spring_forward_in_new_york():
    ny = T("America/New_York")
    s = S("day", "02:30")                                    # skipped on 8 Mar 2026 (02:00 -> 03:00)
    got = next_run(s, ny, datetime(2026, 3, 8, 0, 0))
    assert got == datetime(2026, 3, 8, 7, 30)                # old offset (EST, -5) applied: 03:30 EDT
    assert next_run(s, ny, got) == datetime(2026, 3, 9, 6, 30)


def test_autumn_repeated_hour_runs_once_in_new_york():
    ny = T("America/New_York")
    s = S("day", "01:30")                                    # happens twice on 1 Nov 2026
    first = next_run(s, ny, datetime(2026, 11, 1, 0, 0))
    assert first == datetime(2026, 11, 1, 5, 30)             # the EDT occurrence
    assert next_run(s, ny, first) == datetime(2026, 11, 2, 6, 30)   # not the 06:30 UTC repeat


def test_midnight_run_time():
    s = S("day", "00:00")
    dubai = T("Asia/Dubai")
    assert next_run(s, dubai, datetime(2026, 11, 23, 19, 59)) == datetime(2026, 11, 23, 20, 0)
    assert next_run(s, dubai, datetime(2026, 11, 23, 20, 0)) == datetime(2026, 11, 24, 20, 0)
    assert next_run(s, T("UTC"), datetime(2026, 12, 31, 0, 0)) == datetime(2027, 1, 1, 0, 0)


def test_midnight_run_on_a_dst_day_london():
    s = S("day", "00:00")
    assert next_run(s, LONDON, datetime(2026, 3, 28, 12)) == datetime(2026, 3, 29, 0, 0)      # GMT
    assert next_run(s, LONDON, datetime(2026, 3, 29, 12)) == datetime(2026, 3, 29, 23, 0)     # BST: 00:00 on the 30th


def test_month_lengths_28_29_30_31():
    u = T("UTC")
    assert next_run(S("month", "08:00", monthday=28), u, datetime(2027, 2, 1)) == datetime(2027, 2, 28, 8)
    assert next_run(S("month", "08:00", monthday=28), u, datetime(2027, 2, 28, 8)) == datetime(2027, 3, 28, 8)
    assert next_run(S("month", "08:00", monthday=29), u, datetime(2028, 2, 1)) == datetime(2028, 2, 29, 8)   # leap
    assert next_run(S("month", "08:00", monthday=29), u, datetime(2027, 2, 1)) == datetime(2027, 3, 29, 8)   # no 29 Feb
    assert next_run(S("month", "08:00", monthday=30), u, datetime(2027, 1, 30, 8)) == datetime(2027, 3, 30, 8)
    assert next_run(S("month", "08:00", monthday=30), u, datetime(2027, 4, 1)) == datetime(2027, 4, 30, 8)


def test_day_31_runs_only_in_31_day_months():
    s = S("month", "08:00", monthday=31)
    got = datetime(2026, 12, 31, 8)
    seq = []
    for _ in range(7):
        got = next_run(s, T("UTC"), got)
        seq.append(got)
    assert seq == [datetime(2027, 1, 31, 8), datetime(2027, 3, 31, 8), datetime(2027, 5, 31, 8),
                   datetime(2027, 7, 31, 8), datetime(2027, 8, 31, 8), datetime(2027, 10, 31, 8),
                   datetime(2027, 12, 31, 8)]


def test_year_boundaries():
    u = T("UTC")
    assert next_run(S("day", "23:59"), u, datetime(2026, 12, 31, 23, 59)) == datetime(2027, 1, 1, 23, 59)
    assert next_run(S("week", "08:00", weekday=4), u, datetime(2026, 12, 31)) == datetime(2027, 1, 1, 8)
    # Dubai 02:00 on 1 Jan is 22:00 UTC on 31 Dec
    assert next_run(S("day", "02:00"), T("Asia/Dubai"), datetime(2026, 12, 31, 21, 0)) == datetime(2026, 12, 31, 22, 0)
    p = period_for(ReportFilters(range="last_month"), u, datetime(2027, 1, 1, 8))
    assert (p.first_day, p.last_day) == (date(2026, 12, 1), date(2026, 12, 31))
    p = period_for(ReportFilters(range="last_7_days"), u, datetime(2027, 1, 3, 8))
    assert (p.first_day, p.last_day) == (date(2026, 12, 28), date(2027, 1, 3))  # last_7_days runs through today


def test_period_for_uses_local_date_of_intended_time():
    # 21:00 UTC on the 23rd is already the 24th in Dubai, still the 23rd in London
    assert period_for(ReportFilters(range="today"), T("Asia/Dubai"), datetime(2026, 11, 23, 21)).first_day == date(2026, 11, 24)
    assert period_for(ReportFilters(range="today"), LONDON, datetime(2026, 11, 23, 21)).first_day == date(2026, 11, 23)
    p = period_for(ReportFilters(range="this_month"), T("UTC"), datetime(2026, 2, 28, 8))
    assert (p.first_day, p.last_day) == (date(2026, 2, 1), date(2026, 2, 28))


def test_zone_is_a_parameter_so_a_changed_zone_changes_the_plan():
    s = S("day", "08:00")
    after = datetime(2026, 11, 24, 0, 0)
    assert next_run(s, T("Asia/Dubai"), after) == datetime(2026, 11, 24, 4, 0)
    assert next_run(s, T("America/New_York"), after) == datetime(2026, 11, 24, 13, 0)
    assert next_run(s, T(None), after) == datetime(2026, 11, 24, 8, 0)          # no zone means UTC
    assert next_run(s, T("Not/AZone"), after) == datetime(2026, 11, 24, 8, 0)   # unknown zone falls back to UTC
    assert period_for(ReportFilters(range="today"), T(None), datetime(2026, 11, 24, 23)).first_day == date(2026, 11, 24)


def test_latest_due_across_dst_and_weekly_catch_up():
    s = S("day", "01:30", next_run_at=datetime(2026, 10, 23, 0, 30))
    assert latest_due(s, LONDON, datetime(2026, 10, 26, 12)) == datetime(2026, 10, 26, 1, 30)
    w = S("week", "08:00", weekday=0, next_run_at=datetime(2026, 11, 2, 8))
    assert latest_due(w, T("UTC"), datetime(2026, 11, 25)) == datetime(2026, 11, 23, 8)
