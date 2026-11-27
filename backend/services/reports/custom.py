"""The custom report builder. Grouping: each call's group as one SQL CASE (an index into the plan's groups), and the
group totals and the overall total counted in the database within the viewer's scope, so subtotals and totals match
the call log. Labels and cells follow the reports' one rule for each kind of value: department_cell's departments,
person_cell's people, shown_number's numbers, shown_name's names, OUTCOME_LABELS, and period_summary's day, week and
month spans on the organisation's clock. Building: the definition's columns the viewer may see, in one of three
layouts (a table of calls, a summary by group, or a chart and the summary); summaries and action items decrypted only
through call_detail.summaries, for the page's calls, never an opted-out caller's."""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import ColumnElement, and_, case, column, func, not_, or_, select, true

from backend.models import CallLog, Disposition
from backend.permissions import Cap
from backend.schemas.report_builder import DATE_GROUPS, Formats, PageSetup
from backend.schemas.reports import (
    BarRow,
    Column,
    GroupBlock,
    LineChart,
    LinePoint,
    ReportResult,
    Series,
    StackedBars,
    Table,
)
from backend.services import caller_data, caller_numbers, local_time
from backend.services.reports import call_detail
from backend.services.reports import fields as catalogue
from backend.services.reports.callers import OPTED_OUT_HIDDEN
from backend.services.reports.fields import FIELDS, allowed
from backend.services.reports.filters import (
    _MONTHS,
    NO_DEPARTMENT_LABEL,
    NO_ONE,
    OTHER_DEPARTMENTS_LABEL,
    OUTCOME_LABELS,
    _day,
    department_cell,
    number_text,
    offset_segments,
    person_cell,
    report_header,
    report_query,
    resolve_period,
    scoped_filters,
    shown_name,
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
    from sqlalchemy import Select, Subquery
    from sqlalchemy.orm import Session

    from backend.schemas.report_builder import ColumnChoice, CustomDefinition, DateFormat
    from backend.schemas.reports import Period, ReportFilters, ReportRequest
    from backend.services.reports.exporters import Line
    from backend.services.reports.fields import Field
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

CHOOSE_COLUMNS = "Choose the report's columns."
BAR_GROUPS = 30  # the bar chart draws the first 30 groups; the table lists them all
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


# --- building
TITLE = "Custom report"
EVERY_CALL = "Every call, one row each"
GROUP_KEY = "custom_group_key"  # the group index's label in a row read, as group_totals names it
MASKABLE = frozenset(f.key for f in FIELDS.values() if f.maskable)  # unsortable while numbers are masked


@dataclass(frozen=True)
class _Build:
    definition: CustomDefinition
    filters: ReportFilters  # scoped_filters(...)'s output
    period: Period
    chosen: list[tuple[ColumnChoice, Field]]  # the columns this viewer may see, in the definition's order
    plan: GroupPlan | None
    aggregates: list[tuple[str, ColumnElement]]


def custom_row_cap(definition: CustomDefinition, scope: OrgScope) -> int | None:
    """ENCRYPTED_ROW_LIMIT for a table that shows this viewer a summary or action items column (each row decrypted);
    None otherwise, the usual cap: a summary layout shows nothing encrypted, and a column the viewer can't see is
    dropped, not decrypted."""
    if definition.layout != "table":
        return None
    if any(FIELDS[c.field].encrypted and allowed(FIELDS[c.field], scope) for c in definition.columns):
        return catalogue.ENCRYPTED_ROW_LIMIT
    return None


def _cap(definition: CustomDefinition, scope: OrgScope, ctx: ReportContext) -> int:
    usual = call_detail.row_cap(ctx)
    return min(usual, custom_row_cap(definition, scope) or usual)


def _setup(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> _Build:
    d = req.definition
    if d is None:
        raise CustomRefused(CHOOSE_COLUMNS)
    if (refused := refusal(scope, d)) is not None:
        raise refused
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    chosen = [(c, FIELDS[c.field]) for c in d.columns if allowed(FIELDS[c.field], scope)]
    plan = None if d.group_by == "none" else group_plan(db, scope, f, period, ctx, d)
    return _Build(d, f, period, chosen, plan, aggregates([field for _, field in chosen]))


def _words(kind: str, calls: int) -> str:
    """ "Subtotal: 1 call", "Total: 1,234 calls"."""
    return f"{kind}: {number_text(calls)} {'call' if calls == 1 else 'calls'}"


def _words_key(keys: list[str]) -> str | None:
    """The first column without a total, which carries a subtotal's or total's words; None when every one has one."""
    return next((k for k in keys if k == "group" or FIELDS[k].aggregate is None), None)


def _with_words(totals: dict[str, Any], key: str | None, kind: str) -> dict[str, Any]:
    out = dict(totals)
    if key is not None:
        out[key] = _words(kind, totals["calls"])
    return out


# --- the table of calls
def _value(field: Field, scope: OrgScope) -> ColumnElement:
    """A field's SQL as rows read and sort it: a call's extension only when its department is in view (Project 0)."""
    if field.key == "transferred_to_extension" and scope.departments is not None:
        return case((in_view_clause(scope), CallLog.transferred_to_extension), else_=None)
    return field.expression()


def _table_columns(b: _Build, scope: OrgScope) -> list[Column]:
    """The viewer's columns as labelled. Call detail's sort rule: a department-limited viewer can't sort by
    department or person, and while numbers are masked no maskable column sorts."""
    blocked = call_detail.unsortable(scope, b.filters, MASKABLE)
    return [Column(key=field.key, label=choice.label or field.label, kind=field.kind,
                   sortable=field.sortable and field.key not in blocked) for choice, field in b.chosen]


@dataclass(frozen=True)
class _RowsQuery:
    """The table's calls in report order: by group, then the sort (the request's, else the definition's; one this
    viewer can't sort by falls back to newest first), then id. The scoped query is a subquery whose group key,
    sort value and id are plain columns, so a stream pages on them (keyset) without rendering the group CASE again."""
    sub: Subquery
    desc: bool
    grouped: bool

    def read(self, after: tuple | None = None) -> Select:
        """The calls after `after` (a cursor from `cursor`), in report order; every call with None."""
        c = self.sub.c
        q = select(self.sub)
        if after is not None:
            key, value, last_id = after
            later = call_detail.keyset_after(c._sort, value, last_id, self.desc, id_column=c._id)
            q = q.where(or_(c[GROUP_KEY] > key, and_(c[GROUP_KEY] == key, later)) if self.grouped else later)
        order = [c[GROUP_KEY]] if self.grouped else []
        return q.order_by(*order, c._sort.desc() if self.desc else c._sort.asc(), c._id.desc())

    def cursor(self, call: Any) -> tuple:
        return (call[GROUP_KEY] if self.grouped else None, call["_sort"], call["_id"])


def _rows_query(b: _Build, scope: OrgScope, req: ReportRequest, ctx: ReportContext,
                columns: list[Column]) -> _RowsQuery:
    sort, desc = (req.sort, req.desc) if req.sort else (b.definition.sort, b.definition.desc)
    by = _value(FIELDS[sort], scope) if sort in {c.key for c in columns if c.sortable} else None
    if by is None:
        by, desc = CallLog.started_at, True
    selected: list[ColumnElement] = [CallLog.id.label("_id"), CallLog.tenant_id.label("_tenant"),
                                     CallLog.caller_e164.label("_e164"), CallLog.department.label("_department"),
                                     by.label("_sort")]
    if b.plan is not None:
        selected.append(b.plan.key.label(GROUP_KEY))
    selected += [_value(field, scope).label(field.key) for _, field in b.chosen if not field.encrypted]
    sub = report_query(scope, b.filters, b.period.start, b.period.end, selected, zone=ctx.time_zone).subquery()
    return _RowsQuery(sub, desc, b.plan is not None)


def _cell(field: Field, value: Any, call: Any, b: _Build, scope: OrgScope, ctx: ReportContext) -> Any:
    if field.display == "outcome":
        return None if value is None else OUTCOME_LABELS[value.value]
    if field.display == "department":
        return department_cell(value, scope, ctx)
    if field.display == "person":
        return person_cell(value, call["_department"], scope)
    if field.display == "number":
        return shown_number(value, b.filters)
    if field.display == "name":
        return shown_name(value, b.filters)
    if field.kind == "bool" and value is not None:
        return bool(value)
    return value


def _opted_out(db: Session, page: Sequence) -> set[int]:
    """The page's calls from callers who opted out, each organisation's numbers checked in that organisation."""
    numbers: dict[int, set[str]] = {}
    for call in page:
        if call["_e164"]:
            numbers.setdefault(call["_tenant"], set()).add(call["_e164"])
    hidden: set[int] = set()
    for tenant_id, theirs in numbers.items():
        out = caller_data.opted_out_numbers(db, tenant_id, theirs)
        hidden |= {call["_id"] for call in page if call["_tenant"] == tenant_id and call["_e164"] in out}
    return hidden


def _rows(db: Session, b: _Build, scope: OrgScope, ctx: ReportContext, page: Sequence) -> list[dict]:
    """The rows for these calls. An opted-out caller's name, company, reference, summary and action items stay
    empty (Project 4); summaries and action items are read through call_detail.summaries for the others alone."""
    rows = [{field.key: None if field.encrypted else _cell(field, call[field.key], call, b, scope, ctx)
             for _, field in b.chosen} for call in page]
    keys = {field.key for _, field in b.chosen}
    hidden = _opted_out(db, page) if keys & set(OPTED_OUT_HIDDEN) else set()
    for row, call in zip(rows, page, strict=True):
        if call["_id"] in hidden:
            row.update({k: None for k in OPTED_OUT_HIDDEN if k in row})
    if keys & {"ai_summary", "action_items"}:  # chosen only with calls.view (allowed)
        found = call_detail.summaries(db, scope, [call["_id"] for call in page if call["_id"] not in hidden])
        for row, call in zip(rows, page, strict=True):
            summary, items = found.get(call["_id"], (None, None))
            for key, value in (("ai_summary", summary), ("action_items", items)):
                if key in row:
                    row[key] = value
    return rows


def _blocks(plan: GroupPlan, totals: dict[int, dict[str, Any]], words: str | None, first: int,
            size: int) -> list[GroupBlock]:
    """The groups on the rows [first, first + size): where each starts on the page and how many rows it has there,
    whether it began on an earlier page, and its subtotal when it ends on this one."""
    blocks: list[GroupBlock] = []
    before, end = 0, first + size
    for g in plan.groups:
        if before >= end:
            break
        t = totals.get(g.index)
        if not t:
            continue
        calls = t["calls"]
        lo, hi = max(before, first), min(before + calls, end)
        if lo < hi:
            blocks.append(GroupBlock(label=g.label, start=lo - first, count=hi - lo, continued=before < first,
                                     subtotal=_with_words(t, words, "Subtotal") if before + calls <= end else None))
        before += calls
    return blocks


def _calls_table(db: Session, b: _Build, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> dict:
    columns = _table_columns(b, scope)
    words = _words_key([c.key for c in columns])
    total = _with_words(overall_total(db, scope, b.filters, b.period, b.aggregates, zone=ctx.time_zone), words,
                        "Total")
    cap = _cap(b.definition, scope, ctx)
    page, size = (1, 0) if ctx.streamed else (1, cap) if ctx.for_export else (req.page, req.page_size)
    first = (page - 1) * size
    rows: list[dict] = []
    blocks: list[GroupBlock] = []
    if size:
        query = _rows_query(b, scope, req, ctx, columns).read()  # one page on screen: OFFSET is fine
        read = db.execute(query.offset(first).limit(size)).mappings().all()
        rows = _rows(db, b, scope, ctx, read)
        if b.plan is not None:
            totals = group_totals(db, scope, b.filters, b.period, b.plan, b.aggregates, zone=ctx.time_zone)
            blocks = _blocks(b.plan, totals, words, first, size)
    table = Table(key="calls", title="Calls", columns=columns, rows=rows, groups=blocks, total=total,
                  total_rows=total["calls"], page=page, page_size=size)
    return {"tables": [table], "truncated": total["calls"] > cap}


# --- the summary and its chart
def _summary_rows(db: Session, b: _Build, scope: OrgScope, ctx: ReportContext) -> list[dict]:
    """One row per group: its calls and each totalled column. Date groups keep their empty buckets."""
    plan = b.plan
    if plan is None:  # the definition's validator requires a group for these layouts
        raise ValueError("A summary needs a group")
    totals = group_totals(db, scope, b.filters, b.period, plan, b.aggregates, zone=ctx.time_zone)
    empty = {"calls": 0, **{k: 0 if FIELDS[k].aggregate == "count_true" else None for k, _ in b.aggregates}}
    return [{"group": g.label, **totals.get(g.index, empty)} for g in plan.groups
            if plan.keep_empty or g.index in totals]


def _summary(db: Session, b: _Build, scope: OrgScope, ctx: ReportContext) -> dict:
    d = b.definition
    columns = [Column(key="group", label=GROUP_NAMES[d.group_by], kind="text"),
               Column(key="calls", label="Calls", kind="int"),
               *(Column(key=field.key, label=choice.label or field.label,
                        kind="int" if field.kind == "bool" else field.kind)
                 for choice, field in b.chosen if field.aggregate is not None)]
    rows = _summary_rows(db, b, scope, ctx)
    counted = overall_total(db, scope, b.filters, b.period, b.aggregates, zone=ctx.time_zone)
    total = {"group": _words("Total", counted["calls"]), **counted}
    title = f"Calls by {GROUP_NAMES[d.group_by].lower()}"
    bars = line = None
    if d.layout == "chart_and_table" and d.chart == "line":
        line = LineChart(title=title, points=[LinePoint(label=r["group"], value=r["calls"]) for r in rows])
    elif d.layout == "chart_and_table":
        bars = StackedBars(title=title + (f", first {BAR_GROUPS}" if len(rows) > BAR_GROUPS else ""),
                           series=[Series(key="calls", label="Calls")],
                           rows=[BarRow(label=r["group"], values=[r["calls"]], total=r["calls"])
                                 for r in rows[:BAR_GROUPS]])
    shown = [] if ctx.streamed else rows  # a streamed download takes the rows from stream_custom
    table = Table(key="summary", title="Summary", columns=columns, rows=shown, total=total, total_rows=len(rows),
                  page=1, page_size=max(len(shown), 1))
    return {"tables": [table], "bars": bars, "line": line}


def build_custom(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    """A custom definition as a report, in the viewer's scope: their columns only, rows and groups in report order,
    subtotals and totals counted in the database. Raises CustomRefused (never HTTPException), as `refusal` decides,
    and CallerNumbersNotReady for a caller group before the backfill. With ctx.streamed, the head only: no table rows
    or groups (stream_custom gives them), everything else as on screen, the chart included."""
    b = _setup(db, scope, req, ctx)
    d = b.definition
    parts = _calls_table(db, b, scope, req, ctx) if d.layout == "table" else _summary(db, b, scope, ctx)
    return ReportResult(
        key="custom", title=TITLE,
        subtitle=EVERY_CALL if d.group_by == "none" else f"Calls by {GROUP_NAMES[d.group_by].lower()}",
        page=PageSetup(orientation=d.orientation, paper=d.paper),
        formats=Formats(date=d.date_format, duration=d.duration_format),
        download_limit=custom_row_cap(d, scope), **parts, **report_header(b.filters, b.period, ctx))


def stream_custom(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> Iterator[list[Line]]:
    """A download's table as (kind, value) lines (exporters.Line), call_detail.CHUNK rows per read, each read
    followed by a commit. The table of calls: each group's ("heading", label) where it starts and ("subtotal", row)
    where it ends (the next group starts, or the calls do), up to the download's cap (a group the cap cuts has no
    subtotal). Reads page on (group, sort value, id), so calls added or removed meanwhile never repeat or skip a
    row. A summary: its rows, as one chunk. The total is the head's (build_custom)."""
    b = _setup(db, scope, req, ctx)
    if b.definition.layout != "table":
        rows = _summary_rows(db, b, scope, ctx)
        db.commit()
        if rows:
            yield [("row", row) for row in rows]
        return
    columns = _table_columns(b, scope)
    words = _words_key([c.key for c in columns])
    totals = {} if b.plan is None else group_totals(db, scope, b.filters, b.period, b.plan, b.aggregates,
                                                    zone=ctx.time_zone)
    labels = {} if b.plan is None else {g.index: g.label for g in b.plan.groups}
    query = _rows_query(b, scope, req, ctx, columns)
    db.commit()

    def subtotal(g: int, seen: int) -> Line:
        # a group that only appeared after the totals were counted: its rows read, nothing summed
        t = totals.get(g) or {"calls": seen, **{k: None for k, _ in b.aggregates}}
        return ("subtotal", _with_words(t, words, "Subtotal"))

    left, after, current, seen = _cap(b.definition, scope, ctx), None, None, 0
    while left > 0:
        size = min(call_detail.CHUNK, left)
        last_read = size == left  # the cap's last read: one row more tells whether its group goes on
        page = db.execute(query.read(after).limit(size + 1 if last_read else size)).mappings().all()
        following = page[size] if len(page) > size else None
        page = page[:size]
        rows = _rows(db, b, scope, ctx, page)
        db.commit()
        lines: list[Line] = []
        for call, row in zip(page, rows, strict=True):
            if b.plan is not None and call[GROUP_KEY] != current:
                if current is not None:
                    lines.append(subtotal(current, seen))
                current, seen = call[GROUP_KEY], 0
                lines.append(("heading", labels[current]))
            lines.append(("row", row))
            seen += 1
        ended = len(page) < size or (last_read and following is None)
        if current is not None and (ended or (last_read and following[GROUP_KEY] != current)):
            lines.append(subtotal(current, seen))  # a group the cap cuts has none
        if lines:
            yield lines
        if ended or last_read:
            return
        left -= size
        after = query.cursor(page[-1])
