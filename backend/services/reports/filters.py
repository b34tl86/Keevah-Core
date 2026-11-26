"""Report filters: the dates they cover, the query they make, the chips that say what was asked for, and the text
every report shows numbers in."""
from __future__ import annotations

import math
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import ColumnElement, Select, false, or_, select

from backend.database import utcnow
from backend.models import CallLog, Disposition, Tenant
from backend.schemas.reports import Card, Period, ReportFilters
from backend.services import local_time
from backend.services.call_service import _NUMBER_LIKE, _NUMBER_SEPARATORS, in_scope
from backend.services.returning_callers import STAFF_MATCHES

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

NO_DEPARTMENT = "none"
OTHER_DEPARTMENTS = "other"
OTHER_DEPARTMENTS_LABEL = "Other departments"
NO_DEPARTMENT_LABEL = "No department"
# The person filter of a limited viewer who asked for people and has none left. No stored name equals it.
NOBODY = "\x00"

OUTCOME_LABELS = {
    "completed": "Answered by Keeva", "transferred": "Put through", "voicemail": "Message taken",
    "abandoned": "Abandoned", "blocked": "Blocked",
}

_RANGE_WORDS = {
    "today": "today", "yesterday": "yesterday", "last_7_days": "last 7 days", "last_30_days": "last 30 days",
    "this_month": "this month", "last_month": "last month",
}
# Days back from today to the first and last day of each quick range, as dashboard_stats._PRESET_SPAN.
_RANGE_SPAN = {"today": (0, 0), "yesterday": (1, 1), "last_7_days": (6, 0), "last_30_days": (29, 0)}
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_EXTENSION_KEY = re.compile(r"ext \S+")
MASK = "•••"
PLAIN_BELOW = 10  # under this many earlier calls (or minutes, seconds), change_note gives the plain difference


# --- labels
def department_label(key: str) -> str:
    """A department key as words ("front_desk" -> "Front desk"); an unmapped "ext 1999" as given. The screen's
    departmentLabel."""
    if key == NO_DEPARTMENT:
        return NO_DEPARTMENT_LABEL
    if _EXTENSION_KEY.fullmatch(key):
        return key
    text = key.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _department_name(key: str, ctx: ReportContext) -> str:
    return ctx.department_labels.get(key) or department_label(key)


def department_cell(key: str | None, scope: OrgScope, ctx: ReportContext) -> str:
    """A call's department as a table shows it. A department-limited member sees the departments that aren't theirs
    (and calls about none) as one "Other departments"."""
    if scope.departments is not None and (key is None or key not in scope.departments):
        return OTHER_DEPARTMENTS_LABEL
    if key is None:
        return NO_DEPARTMENT_LABEL
    return _department_name(key, ctx)


# --- scope
def tenants_in_view(db: Session, scope: OrgScope) -> list[Tenant]:
    """The scope's organisation, or every one by name for an operator's all-organisations view."""
    if scope.tenant is None:
        return list(db.scalars(select(Tenant).order_by(Tenant.name)))
    return [scope.tenant]


def department_keys(tenants: list[Tenant]) -> set[str]:
    return {key for t in tenants for key in (t.department_extensions or {})}


def in_view(department: str | None, scope: OrgScope) -> bool:
    """Whether a department is one the viewer may see named. A department-limited member sees only their own; a call
    about none is out of view, as department_cell treats it."""
    return scope.departments is None or department in scope.departments


def _own_departments(filters: ReportFilters, scope: OrgScope) -> ReportFilters:
    """A department-limited member's departments filter keeps only their own departments; none left means all of
    theirs."""
    if scope.departments is None:
        return filters
    return filters.model_copy(update={"departments": [d for d in filters.departments if d in scope.departments]})


def scoped_filters(filters: ReportFilters, scope: OrgScope, people_departments: dict[str, str | None]) -> ReportFilters:
    """What a department-limited member may ask for: their own departments, and only people in them (a name with no
    known department is dropped). People asked for and none left gives [NOBODY], never [] (which means any person).
    Full access: the filters as asked."""
    if scope.departments is None:
        return filters
    narrowed = _own_departments(filters, scope)
    people = [p for p in filters.people if people_departments.get(p) in scope.departments]
    if filters.people and not people:
        people = [NOBODY]
    return narrowed.model_copy(update={"people": people})


# --- the period
def _day(d: date) -> str:
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


def _period_label(first: date, last: date) -> str:
    if first == last:
        return _day(first)
    if first.year != last.year:
        return f"{_day(first)} – {_day(last)}"
    if first.month != last.month:
        return f"{first.day} {_MONTHS[first.month - 1]} – {_day(last)}"
    return f"{first.day}–{_day(last)}"


def _days(filters: ReportFilters, today: date) -> tuple[date, date]:
    if filters.range == "custom":
        return filters.date_from, filters.date_to  # type: ignore[return-value]  # ReportFilters requires both
    if filters.range == "this_month":
        return today.replace(day=1), today
    if filters.range == "last_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    back_first, back_last = _RANGE_SPAN[filters.range]
    return today - timedelta(days=back_first), today - timedelta(days=back_last)


def resolve_period(filters: ReportFilters, zone: str, today: date) -> Period:
    """The local days asked for, as stored UTC bounds, and the same number of days just before. While the period
    runs through today, the days before are compared only up to this time of day."""
    tz = local_time.zone(zone)
    first, last = _days(filters, today)
    n = (last - first).days + 1
    start = local_time.start_of_day(first, tz)
    end = local_time.start_of_day(last + timedelta(days=1), tz)
    prev_start = local_time.start_of_day(first - timedelta(days=n), tz)
    to_today = first <= today <= last
    prev_end = start
    if to_today:
        now = local_time._now().astimezone(UTC).replace(tzinfo=None)
        prev_end = prev_start + (min(now, end) - start)
    return Period(range=filters.range, first_day=first, last_day=last, start=start, end=end, prev_start=prev_start,
                  prev_end=prev_end, label=_period_label(first, last), to_today=to_today)


def compared_with(period: Period) -> str:
    n = (period.last_day - period.first_day).days + 1
    against = "the day before" if n == 1 else f"the {n} days before"
    return f"{against} by this time" if period.to_today else against


# --- the query
def _prefix(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"


def _caller_number_clause(value: str, match: str) -> ColumnElement[bool]:
    """The number as typed and, for a number copied from the screen ("+971 50 555 0101"), in the stored compact
    form too, as the call log's search does."""
    forms = [value]
    if _NUMBER_LIKE.fullmatch(value) and sum(c.isdigit() for c in value) >= 3:
        compact = _NUMBER_SEPARATORS.sub("", value)
        if compact != value:
            forms.append(compact)
    if match == "exact":
        return CallLog.caller_id.in_(forms)
    return or_(*(CallLog.caller_id.ilike(_prefix(form), escape="\\") for form in forms))


def _clauses(filters: ReportFilters) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = []
    if filters.departments:
        named = [d for d in filters.departments if d != NO_DEPARTMENT]
        either = [CallLog.department.in_(named)] if named else []
        if NO_DEPARTMENT in filters.departments:
            either.append(CallLog.department.is_(None))
        where.append(or_(*either))
    if filters.people == [NOBODY]:
        where.append(false())
    elif filters.people:
        where.append(CallLog.put_through_to.in_(filters.people))
    if filters.outcomes:
        where.append(CallLog.disposition.in_(filters.outcomes))
    if filters.caller_number:
        where.append(_caller_number_clause(filters.caller_number, filters.caller_match))
    if filters.callers == "staff":
        where.append(CallLog.staff_match.in_(STAFF_MATCHES))
    elif filters.callers == "outside":
        where.append(or_(CallLog.staff_match.is_(None), CallLog.staff_match.not_in(STAFF_MATCHES)))
    if filters.hours == "business":
        where.append(CallLog.after_hours.is_not(True))
    elif filters.hours == "after":
        where.append(CallLog.after_hours.is_(True))
    if not filters.include_test:
        where.append(CallLog.is_test.is_(False))
    if filters.returned != "all":
        where.append(CallLog.disposition == Disposition.voicemail)
        where.append(CallLog.returned_at.is_not(None) if filters.returned == "returned"
                     else CallLog.returned_at.is_(None))
    if filters.min_seconds is not None:
        where.append(CallLog.duration_seconds >= filters.min_seconds)
    if filters.max_seconds is not None:
        where.append(CallLog.duration_seconds <= filters.max_seconds)
    if filters.needs_attention:
        where.append(CallLog.needs_attention.is_(True))
    if filters.flagged:
        where.append(CallLog.flagged.is_(True))
    if filters.spam:
        where.append(CallLog.spam_reason.is_not(None))
    return where


def report_query(scope: OrgScope, filters: ReportFilters, start: datetime, end: datetime, columns: Sequence) -> Select:
    """Only `columns`, of the calls the scope may see in [start, end) that match the filters. The scope alone picks
    organisations: filters.tenant_id is how the request chose its scope, and never widens it."""
    return select(*columns).where(
        *in_scope(scope), CallLog.started_at >= start, CallLog.started_at < end,
        *_clauses(_own_departments(filters, scope)))


# --- chips
def _call_length(filters: ReportFilters) -> str | None:
    shortest, longest = filters.min_seconds, filters.max_seconds
    if shortest is not None and longest is not None:
        return f"Call length: {duration_text(shortest)}–{duration_text(longest)}"
    if shortest is not None:
        return f"Call length: at least {duration_text(shortest)}"
    if longest is not None:
        return f"Call length: at most {duration_text(longest)}"
    return None


def filter_chips(filters: ReportFilters, period: Period, ctx: ReportContext) -> list[str]:
    """What the report was asked for, in words, in a fixed order. Date, departments, person and test calls always
    show; the rest only when set. Lists keep the order they were asked in.

    Give it scoped_filters(...)'s output, never the raw request, so a department-limited viewer never sees another
    department's key or person. A masked report masks the caller number here too: its chip must not undo the mask."""
    chips = [f"Date: {period.label if filters.range == 'custom' else _RANGE_WORDS[filters.range]}"]
    if filters.hours == "business":
        chips.append("Business hours only")
    elif filters.hours == "after":
        chips.append("After hours only")
    if filters.departments:
        chips.append("Departments: " + ", ".join(_department_name(d, ctx) for d in filters.departments))
    else:
        chips.append(f"Departments: all ({len(ctx.departments)})" if ctx.departments else "Departments: all")
    if not filters.people:
        chips.append("Person: any")
    elif filters.people == [NOBODY]:
        chips.append("Person: none in your departments")
    else:
        chips.append(f"{'Person' if len(filters.people) == 1 else 'People'}: {', '.join(filters.people)}")
    if filters.outcomes:
        chips.append("Outcomes: " + ", ".join(OUTCOME_LABELS[o.value] for o in filters.outcomes))
    if filters.caller_number:
        shown = shown_number(filters.caller_number, filters)
        chips.append(f"Caller number starts with {shown}" if filters.caller_match == "starts_with"
                     else f"Caller number: {shown}")
    if filters.callers == "staff":
        chips.append("Staff only")
    elif filters.callers == "outside":
        chips.append("Outside callers only")
    chips.append("Includes test calls" if filters.include_test else "Excludes test calls")
    if filters.returned != "all":
        chips.append(f"Messages: {'returned' if filters.returned == 'returned' else 'not returned'}")
    if (length := _call_length(filters)) is not None:
        chips.append(length)
    for on, chip in ((filters.needs_attention, "Needs attention"), (filters.flagged, "Asked for instructions"),
                     (filters.spam, "Likely spam"), (filters.mask_numbers, "Caller numbers masked")):
        if on:
            chips.append(chip)
    if ctx.organisation_count is not None:
        chips.append(f"Organisation: all ({ctx.organisation_count})" if filters.tenant_id is None
                     else f"Organisation: {ctx.organisation}")
    return chips


# --- text
def mask_number(number: str | None) -> str | None:
    """Any value with digits down to its last three ("•••101", "050.123.4567" -> "•••567"); a value without any
    ("anonymous") as given. Digits are decimal digits in any script, as the screen's maskNumber (\\p{Nd})."""
    if number is None:
        return None
    digits = "".join(c for c in number if c.isdecimal())
    return f"{MASK}{digits[-3:]}" if digits else number


def shown_number(number: str | None, filters: ReportFilters) -> str | None:
    """A number as the report shows it: masked when the report hides caller numbers."""
    return mask_number(number) if filters.mask_numbers else number


def number_text(n: int) -> str:
    return f"{n:,}"


def round_half_up(x: float) -> int:
    return math.floor(x + 0.5)  # half up, as the screen's Math.round


def percent_text(ratio: float | None) -> str:
    return "—" if ratio is None else f"{round_half_up(ratio * 100)}%"


def duration_text(seconds: int | None) -> str:
    """m:ss, and h:mm:ss from an hour: "0:14", "3:42", "1:02:05"; "—" for none."""
    if seconds is None:
        return "—"
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def change_note(now: int, before: int, unit: str, against: str) -> tuple[str, int]:
    """ "↑ 20% on the 7 days before" and its direction (1, -1, or 0 for "Same as …"). From fewer than 10 before,
    the plain difference in `unit` instead ("↑ 1 call on …"), never a percentage of next to nothing. The
    dashboard's change line. The plural is `unit` + "s", so pass a count noun such as "call"."""
    difference = now - before
    size = abs(difference)
    if before < PLAIN_BELOW:
        amount = f"{number_text(size)} {unit if size == 1 else unit + 's'}"
    else:
        amount = f"{round_half_up(size * 100 / before)}%"
    if size == 0 or amount == "0%":
        return f"Same as {against}", 0
    direction = 1 if difference > 0 else -1
    return f"{'↑' if direction > 0 else '↓'} {amount} on {against}", direction


# --- the parts every report shares
def card(key: str, label: str, value: int, note: str | None = None, tone: str = "neutral") -> Card:
    """A headline count, shown with thousands separators."""
    return Card(key=key, label=label, value=value, display=number_text(value), note=note, tone=tone)


def report_header(filters: ReportFilters, period: Period, ctx: ReportContext) -> dict:
    """The header fields every report carries, for ReportResult(**...). `filters` are scoped_filters(...)'s output."""
    return {"organisation": ctx.organisation, "generated_by": ctx.generated_by, "generated_at": utcnow(),
            "time_zone": ctx.time_zone, "period_label": period.label, "chips": filter_chips(filters, period, ctx)}
