"""The period summary: calls by day, week or month, each with its change on the period before. One query of plain
columns for every period and its comparison span, counted from a sorted list; nothing is decrypted. Periods the
organisation no longer keeps (retention) read "Not kept", never 0."""
from __future__ import annotations

from bisect import bisect_left
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from backend.models import CallLog
from backend.schemas.reports import (
    BarRow,
    Column,
    ReportRequest,
    ReportResult,
    Series,
    StackedBars,
    Table,
)
from backend.services import local_time
from backend.services.reports.department_summary import OUTCOMES
from backend.services.reports.filters import (
    _MONTHS,
    OUTCOME_LABELS,
    _day,
    _period_label,
    change_note,
    compared_with,
    report_header,
    report_query,
    resolve_period,
    round_half_up,
    scoped_filters,
    tenants_in_view,
)

if TYPE_CHECKING:
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

NOT_KEPT = "Not kept"
_WORDS = {"day": "day", "week": "week", "month": "month"}

COLUMNS = [
    Column(key="period", label="Period", kind="text"),
    Column(key="total", label="Calls", kind="int"),
    Column(key="completed", label="Answered by Keeva", kind="int"),
    Column(key="transferred", label="Put through", kind="int"),
    Column(key="voicemail", label="Messages", kind="int"),
    Column(key="abandoned", label="Abandoned", kind="int"),
    Column(key="blocked", label="Blocked", kind="int"),
    Column(key="average_seconds", label="Average length", kind="duration"),
    Column(key="change", label="Change", kind="text"),
]


def _month_end(d: date) -> date:
    return (d.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)


def buckets(first: date, last: date, by: str) -> list[tuple[date, date]]:
    """The calendar days, ISO weeks (Monday to Sunday) or months from `first` to `last`, the first and last cut to them."""
    out: list[tuple[date, date]] = []
    day = first
    while day <= last:
        end = {"day": day, "week": day + timedelta(days=6 - day.weekday()), "month": _month_end(day)}[by]
        end = min(end, last)
        out.append((day, end))
        day = end + timedelta(days=1)
    return out


def bucket_label(first: date, last: date, by: str) -> str:
    if by == "day":
        return _day(first)
    if by == "month" and first.day == 1 and last == _month_end(first):
        return f"{_MONTHS[first.month - 1]} {first.year}"
    return _period_label(first, last)


def retention_cutoff(db: Session, scope: OrgScope) -> datetime | None:
    """Calls before this are gone: now minus the organisation's retention, as naive UTC. For every organisation, the
    latest cut-off of any of them. None when none has a retention set."""
    now = local_time._now().astimezone(UTC).replace(tzinfo=None)
    cutoffs = [now - timedelta(days=t.retention_days) for t in tenants_in_view(db, scope) if t.retention_days]
    return max(cutoffs) if cutoffs else None


def _row(label: str, calls: list[tuple[str, int | None]], change: str | None) -> dict:
    outcomes = [o for o, _ in calls]
    timed = [seconds or 0 for o, seconds in calls if o != "blocked"]  # averages leave out blocked calls
    return {
        "period": label, "total": len(calls), **{o: outcomes.count(o) for o in OUTCOMES},
        "average_seconds": round_half_up(sum(timed) / len(timed)) if timed else None, "change": change}


def build_period_summary(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    by = f.period_by
    cutoff = retention_cutoff(db, scope)

    spans = [(first, last, resolve_period(
        f.model_copy(update={"range": "custom", "date_from": first, "date_to": last}), ctx.time_zone, ctx.today))
        for first, last in buckets(period.first_day, period.last_day, by)]

    # One read, from the earliest comparison span to the end (a cut-short first period has the latest, not the
    # earliest); every count below is a slice of it.
    found = db.execute(report_query(
        scope, f, min(span.prev_start for _, _, span in spans), period.end,
        [CallLog.started_at, CallLog.disposition, CallLog.duration_seconds],
        zone=ctx.time_zone).order_by(CallLog.started_at)).all()
    times = [started_at for started_at, _, _ in found]
    calls = [(disposition.value, seconds) for _, disposition, seconds in found]

    def slice_of(start: datetime, end: datetime) -> tuple[int, int]:
        return bisect_left(times, start), bisect_left(times, end)

    rows: list[dict] = []
    kept: list[tuple[str, list[tuple[str, int | None]]]] = []
    for first, last, span in spans:
        label = bucket_label(first, last, by)
        if cutoff is not None and span.start < cutoff:
            rows.append({"period": label, "total": None, **dict.fromkeys(OUTCOMES), "average_seconds": None,
                         "change": NOT_KEPT})
            continue
        lo, hi = slice_of(span.start, span.end)
        in_period = calls[lo:hi]
        change = None
        if cutoff is None or span.prev_start >= cutoff:
            before_lo, before_hi = slice_of(span.prev_start, span.prev_end)
            change = change_note(len(in_period), before_hi - before_lo, "call", compared_with(span))[0]
        rows.append(_row(label, in_period, change))
        kept.append((label, in_period))

    word = _WORDS[by]
    everything = [call for _, in_period in kept for call in in_period]
    chips = report_header(f, period, ctx)
    chips["chips"].insert(1, f"Totals by {word}")
    return ReportResult(
        key="period_summary", title="Period summary", subtitle=f"Calls by {word}", **chips,
        bars=StackedBars(
            title=f"Outcomes by {word}", series=[Series(key=o, label=OUTCOME_LABELS[o]) for o in OUTCOMES],
            rows=[BarRow(label=label, values=[[o for o, _ in in_period].count(o) for o in OUTCOMES],
                         total=len(in_period)) for label, in_period in kept]),
        tables=[Table(key="periods", title=f"By {word}", columns=COLUMNS, rows=rows, total=_row("Total", everything, None),
                      total_rows=len(rows), page=1, page_size=max(len(rows), 1))],
        truncated=False,
    )
