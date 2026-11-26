"""When a scheduled report runs, in the organisation's own time zone, and which days each run covers.

Pure time logic. Times in and out are naive UTC, as the database stores them. The zone comes from the tenant passed
in, so a change of the organisation's zone takes effect on the next call.
"""
from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from backend.schemas.reports import Period, ReportFilters
from backend.services import local_time
from backend.services.reports.filters import resolve_period

RANGE_NEEDS_MONTHLY = frozenset({"this_month", "last_month"})
_SEARCH_DAYS = 400


def next_run(schedule, tenant, after: datetime) -> datetime:
    """The first planned run strictly after `after`. A month day the month lacks (31 in April) is skipped."""
    tz = local_time.zone(tenant.time_zone or "UTC")
    hour, minute = map(int, schedule.at.split(":"))
    day = after.replace(tzinfo=UTC).astimezone(tz).date()
    for _ in range(_SEARCH_DAYS):
        if (schedule.every == "day" or (schedule.every == "week" and day.weekday() == schedule.weekday)
                or (schedule.every == "month" and day.day == schedule.monthday)):
            # fold=0: a time the clocks skip is taken as written in the old offset; a repeated one is the first.
            # Compared in UTC, because Python ignores fold when comparing two times in the same zone.
            candidate = datetime.combine(day, time(hour, minute), tzinfo=tz).astimezone(UTC).replace(tzinfo=None)
            if candidate > after:
                return candidate
        day += timedelta(days=1)
    raise ValueError("No run found in the next 400 days")


def latest_due(schedule, tenant, now: datetime) -> datetime:
    """The last planned time at or before `now`, walking on from schedule.next_run_at. Missed slots are not replayed."""
    due = schedule.next_run_at
    for _ in range(_SEARCH_DAYS):
        following = next_run(schedule, tenant, due)
        if following > now:
            break
        due = following
    return due


def period_for(filters: ReportFilters, tenant, intended: datetime) -> Period:
    """The template's relative range, on the local date of the time the run was meant for."""
    zone = tenant.time_zone or "UTC"
    local_day = intended.replace(tzinfo=UTC).astimezone(local_time.zone(zone)).date()
    return resolve_period(filters, zone, local_day)


def range_problem(filters: ReportFilters, every: str) -> str | None:
    if filters.range == "custom":
        return "Templates with fixed dates can't be scheduled. Choose a date range like Last 7 days."
    if filters.range in RANGE_NEEDS_MONTHLY and every != "month":
        return "A report on this month or last month can only be sent monthly."
    return None
