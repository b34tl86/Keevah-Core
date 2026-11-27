"""The custom report builder. This part groups: each call's group as one SQL CASE (an index into the plan's groups), and
the group totals and the overall total counted in the database within the viewer's scope, so subtotals and totals
match the call log. Labels follow the reports' one rule for each kind of value: department_cell's departments,
person_cell's people, shown_number's caller numbers, OUTCOME_LABELS, and period_summary's day, week and month spans
on the organisation's clock."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import ColumnElement, and_, case, column, func, not_, true

from backend.models import CallLog, Disposition
from backend.permissions import Cap
from backend.schemas.report_builder import DATE_GROUPS
from backend.services import caller_numbers, local_time
from backend.services.reports.fields import FIELDS, allowed
from backend.services.reports.filters import (
    _MONTHS,
    NO_DEPARTMENT_LABEL,
    NO_ONE,
    OTHER_DEPARTMENTS_LABEL,
    OUTCOME_LABELS,
    _day,
    department_cell,
    offset_segments,
    report_query,
    shown_number,
)
from backend.services.reports.period_summary import buckets as day_spans
from backend.services.reports.refusals import (
    CALLER_GROUP_NEEDS,
    NO_VISIBLE_COLUMNS,
    ONE_ORGANISATION,
    CallerGroupRefused,
    CustomRefused,
    NoVisibleColumns,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from backend.schemas.report_builder import CustomDefinition, DateFormat
    from backend.schemas.reports import Period, ReportFilters
    from backend.services.reports.fields import Field
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

TOP_CALLERS = 1_000
UNKNOWN = "Unknown"  # a call with no caller number
OTHER_CALLERS = "Other callers"
GROUP_NAMES = {"hour": "Hour", "day": "Day", "week": "Week", "month": "Month", "department": "Department",
               "person": "Person", "caller": "Caller", "outcome": "Outcome"}


class CallerNumbersNotReady(Exception):
    """Grouping by caller before every call's caller number is filled in (Project 4's backfill)."""


@dataclass(frozen=True)
class Bucket:
    start: datetime  # naive UTC, [start, end)
    end: datetime
    label: str


@dataclass(frozen=True)
class Group:
    index: int
    label: str  # as shown: masked for a masked caller


@dataclass(frozen=True)
class GroupPlan:
    key: ColumnElement[int]  # each call's group index
    groups: list[Group]  # in the order the report shows them
    keep_empty: bool  # date groups show their empty buckets; the others only groups with calls


def refusal(scope: OrgScope, d: CustomDefinition) -> CustomRefused | None:
    """Why this person can't run the definition, without a query: grouping by caller needs View call logs and one
    organisation (as Top and repeat callers); a table needs a column open to them (a summary always has Calls)."""
    if d.group_by == "caller":
        if not scope.can(Cap.CALLS_VIEW):
            return CallerGroupRefused(CALLER_GROUP_NEEDS)
        if scope.tenant is None:
            return CallerGroupRefused(ONE_ORGANISATION)
    if d.layout == "table" and not any(allowed(FIELDS[c.field], scope) for c in d.columns):
        return NoVisibleColumns(NO_VISIBLE_COLUMNS)
    return None


# --- dates
def date_text(d: date, date_format: DateFormat) -> str:
    """ "24 Nov 2026", "24/11/2026" or "2026-11-24"."""
    if date_format == "dd/mm/yyyy":
        return f"{d.day:02}/{d.month:02}/{d.year}"
    if date_format == "yyyy-mm-dd":
        return d.isoformat()
    return _day(d)


def _month_text(d: date, date_format: DateFormat) -> str:
    if date_format == "dd/mm/yyyy":
        return f"{d.month:02}/{d.year}"
    if date_format == "yyyy-mm-dd":
        return f"{d.year}-{d.month:02}"
    return f"{_MONTHS[d.month - 1]} {d.year}"


def _hour_starts(start: datetime, end: datetime, zone: str) -> list[datetime]:
    """The naive UTC instants in [start, end) where the organisation's clock reads a whole hour: within each of
    offset_segments' pieces, the UTC minutes where (minute + offset) % 60 == 0."""
    starts: list[datetime] = []
    for seg_start, seg_end, offset in offset_segments(start, end, local_time.zone(zone)):
        at = seg_start.replace(second=0, microsecond=0)
        if at < seg_start:
            at += timedelta(minutes=1)
        at += timedelta(minutes=(-(at.minute + offset)) % 60)
        while at < seg_end:
            starts.append(at)
            at += timedelta(hours=1)
    return starts


def local_buckets(period: Period, zone: str, unit: str, date_format: DateFormat) -> list[Bucket]:
    """The period cut into the organisation's local hours, days, ISO weeks or months: contiguous, in time order, the
    first starting at period.start and the last ending at period.end. The spans are period_summary's; only the labels
    are the builder's ("Week of <Monday>", the chosen date format)."""
    tz = local_time.zone(zone)
    if unit == "hour":
        starts = [period.start, *(s for s in _hour_starts(period.start, period.end, zone) if s > period.start)]
        ends = [*starts[1:], period.end]

        def label(at: datetime) -> str:
            local = at.replace(tzinfo=UTC).astimezone(tz)
            return f"{date_text(local.date(), date_format)} {local.hour:02}:00"

        return [Bucket(s, e, label(s)) for s, e in zip(starts, ends, strict=True)]
    out = []
    for first, last in day_spans(period.first_day, period.last_day, unit):
        if unit == "week":
            text = f"Week of {date_text(first - timedelta(days=first.weekday()), date_format)}"
        elif unit == "month":
            text = _month_text(first, date_format)
        else:
            text = date_text(first, date_format)
        out.append(Bucket(local_time.start_of_day(first, tz), local_time.start_of_day(last + timedelta(days=1), tz),
                          text))
    return out


# --- groups
def in_view_clause(scope: OrgScope) -> ColumnElement[bool]:
    """filters.in_view in SQL: whether the call's department is one the viewer may see named. A call about no
    department is out of view, and the clause is false for it (never NULL), so its negation is safe too."""
    if scope.departments is None:
        return true()
    return and_(CallLog.department.is_not(None), CallLog.department.in_(sorted(scope.departments)))


def _date_plan(period: Period, ctx: ReportContext, d: CustomDefinition) -> GroupPlan:
    buckets = local_buckets(period, ctx.time_zone, d.group_by, d.date_format)
    labels = list(dict.fromkeys(b.label for b in buckets))  # the hour repeated when clocks go back is one group
    at = {label: i for i, label in enumerate(labels)}
    key = case(*((CallLog.started_at < b.end, at[b.label]) for b in buckets), else_=len(labels) - 1)
    return GroupPlan(key, [Group(i, label) for i, label in enumerate(labels)], keep_empty=True)


def _outcome_plan() -> GroupPlan:
    order = list(Disposition)  # OUTCOME_LABELS' order
    key = case(*((CallLog.disposition == x, i) for i, x in enumerate(order)))
    return GroupPlan(key, [Group(i, OUTCOME_LABELS[x.value]) for i, x in enumerate(order)], keep_empty=False)


def group_plan(db: Session, scope: OrgScope, filters: ReportFilters, period: Period, ctx: ReportContext,
               definition: CustomDefinition) -> GroupPlan:
    """The definition's groups and each call's group as SQL. `filters` are scoped_filters(...)'s output.

    Department and person groups are named in A–Z order, then the call with none ("No department", "No one by name"),
    then "Other departments": for a department-limited viewer, every call outside their view, as department_cell and
    person_cell show it. Caller groups are the TOP_CALLERS callers by calls, then first call, then its id (never by
    number, which masking hides); then "Unknown" (no number) and "Other callers". Each number is its own group, even
    when two look alike masked."""
    by = definition.group_by
    if by in DATE_GROUPS:
        return _date_plan(period, ctx, definition)
    if by == "outcome":
        return _outcome_plan()
    zone = ctx.time_zone
    raw = {"department": CallLog.department, "person": CallLog.put_through_to, "caller": CallLog.caller_e164}.get(by)
    if raw is None:
        raise ValueError(f"No groups for group_by={by!r}")
    limited = scope.departments is not None
    if by == "caller":
        if (refused := refusal(scope, definition)) is not None:
            raise refused
        if not caller_numbers.ready(db):
            raise CallerNumbersNotReady
        q = (report_query(scope, filters, period.start, period.end, [raw], zone=zone, where=[raw.is_not(None)])
             .group_by(raw).order_by(func.count().desc(), func.min(CallLog.started_at), func.min(CallLog.id))
             .limit(TOP_CALLERS))
        named = list(db.scalars(q))
        shown = [shown_number(v, filters) or "" for v in named]
        null_label, other_label = UNKNOWN, OTHER_CALLERS
    else:
        # Only names on calls in view: a limited viewer's other calls are all "Other departments".
        q = report_query(scope, filters, period.start, period.end, [raw], zone=zone,
                         where=[raw.is_not(None), in_view_clause(scope)]).distinct()
        values = list(db.scalars(q))
        if by == "department":
            def label_of(v: str) -> str:
                return department_cell(v, scope, ctx)
            null_label = NO_DEPARTMENT_LABEL
        else:
            def label_of(v: str) -> str:
                return v
            null_label = NO_ONE
        named = sorted(values, key=lambda v: (label_of(v).casefold(), v))
        shown = [label_of(v) for v in named]
        other_label = OTHER_DEPARTMENTS_LABEL
    n = len(named)
    null_index, other_index = n, n + 1
    whens: list[tuple[ColumnElement[bool], int]] = []
    if limited and by != "caller":
        whens.append((not_(in_view_clause(scope)), other_index))
    whens.append((raw.is_(None), null_index))
    whens += [(raw == v, i) for i, v in enumerate(named)]
    key = case(*whens, else_=other_index)
    groups = [*(Group(i, s) for i, s in enumerate(shown)), Group(null_index, null_label),
              Group(other_index, other_label)]
    return GroupPlan(key, groups, keep_empty=False)


# --- totals
def aggregates(fields: list[Field]) -> list[tuple[str, ColumnElement]]:
    """Each totalled field's SQL: SUM of a number (NULL when every value is empty), or the count of Yes (0 over no
    calls)."""
    out: list[tuple[str, ColumnElement]] = []
    for f in fields:
        if f.aggregate == "sum":
            out.append((f.key, func.sum(f.expression())))
        elif f.aggregate == "count_true":
            expr = f.expression()
            yes = expr if f.key == "spam" else expr.is_(True)  # spam's expression is already a yes/no
            out.append((f.key, func.coalesce(func.sum(case((yes, 1), else_=0)), 0)))  # 0 over no calls
    return out


def group_totals(db: Session, scope: OrgScope, filters: ReportFilters, period: Period, plan: GroupPlan,
                 aggregates: list[tuple[str, ColumnElement]], *, zone: str) -> dict[int, dict[str, Any]]:
    """{group index: {"calls": n, field: total...}} for the groups with calls, in one grouped query. The key is
    labelled once and GROUP BY names the label (column(), an identifier, not SQL text): grouping by the label
    object would render the CASE again with its own bind parameters, which SQLite counts as another expression."""
    g = plan.key.label("custom_group_key")  # distinctive: never the name of a call_logs column
    q = report_query(scope, filters, period.start, period.end, [g, func.count(), *(e for _, e in aggregates)],
                     zone=zone).group_by(column(g.name))
    keys = [k for k, _ in aggregates]
    return {row[0]: {"calls": row[1], **dict(zip(keys, row[2:], strict=True))} for row in db.execute(q)}


def overall_total(db: Session, scope: OrgScope, filters: ReportFilters, period: Period,
                  aggregates: list[tuple[str, ColumnElement]], *, zone: str) -> dict[str, Any]:
    """The same totals over every call, counted on their own, so the groups adding up to it is a real check."""
    q = report_query(scope, filters, period.start, period.end, [func.count(), *(e for _, e in aggregates)], zone=zone)
    row = db.execute(q).one()
    return {"calls": row[0], **dict(zip((k for k, _ in aggregates), row[1:], strict=True))}
