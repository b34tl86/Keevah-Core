"""The department summary: the owner's mockup. Six headline numbers, outcomes by department, peak hours, and a
department table with a total row. One query of plain columns, counted in one pass; nothing is decrypted."""
from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import CallLog, Disposition
from backend.schemas.reports import (
    BarRow,
    Card,
    Column,
    Heatmap,
    ReportRequest,
    ReportResult,
    Series,
    StackedBars,
    Table,
)
from backend.services import local_time
from backend.services.call_tally import local_slot
from backend.services.reports.filters import (
    NO_DEPARTMENT_LABEL,
    OTHER_DEPARTMENTS_LABEL,
    OUTCOME_LABELS,
    change_note,
    compared_with,
    department_cell,
    duration_text,
    filter_chips,
    number_text,
    percent_text,
    report_query,
    resolve_period,
    round_half_up,
    scoped_filters,
)

if TYPE_CHECKING:
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

OUTCOMES = ("completed", "transferred", "voicemail", "abandoned", "blocked")  # the bars' series order
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
REPEAT_DIGITS = 6  # a number with fewer digits (withheld, "anonymous", an extension) is never a repeat caller
_LAST = (NO_DEPARTMENT_LABEL, OTHER_DEPARTMENTS_LABEL)

COLUMNS = [
    Column(key="department", label="Department", kind="text"),
    Column(key="total", label="Calls", kind="int"),
    Column(key="completed", label="Answered by Keeva", kind="int"),
    Column(key="transferred", label="Put through", kind="int"),
    Column(key="put_through_rate", label="Put-through rate", kind="percent"),
    Column(key="voicemail", label="Messages", kind="int"),
    Column(key="not_returned", label="Not returned", kind="int"),
    Column(key="abandoned", label="Abandoned", kind="int"),
    Column(key="blocked", label="Blocked", kind="int"),
    Column(key="average_seconds", label="Average length", kind="duration"),
    Column(key="average_wait", label="Average wait", kind="duration"),
    Column(key="repeat_callers", label="Repeat callers", kind="int"),
]


class _Tally:
    """One department's calls (or every call), counted. Averages leave out blocked calls."""

    def __init__(self) -> None:
        self.total = 0
        self.outcomes: Counter[str] = Counter()
        self.warm = 0
        self.not_returned = 0
        self.seconds = self.timed = 0
        self.waits = self.waited = self.longest_wait = 0
        self.numbers: Counter[str] = Counter()

    def add(self, outcome: str, warm: bool, returned: bool, seconds: int, wait: int | None, number: str | None) -> None:
        self.total += 1
        self.outcomes[outcome] += 1
        if outcome == "transferred" and warm:
            self.warm += 1
        if outcome == "voicemail" and not returned:
            self.not_returned += 1
        if outcome != "blocked":
            self.seconds += seconds
            self.timed += 1
            if wait is not None:
                self.waits += wait
                self.waited += 1
                self.longest_wait = max(self.longest_wait, wait)
        if number is not None:
            self.numbers[number] += 1

    def average_seconds(self) -> int | None:
        return round_half_up(self.seconds / self.timed) if self.timed else None

    def average_wait(self) -> int | None:
        return round_half_up(self.waits / self.waited) if self.waited else None

    def repeat_callers(self) -> int:
        return sum(1 for calls in self.numbers.values() if calls > 1)

    def row(self, label: str) -> dict:
        n = self.outcomes
        return {
            "department": label, "total": self.total, "completed": n["completed"], "transferred": n["transferred"],
            "put_through_rate": n["transferred"] / self.total if self.total else None,
            "voicemail": n["voicemail"], "not_returned": self.not_returned, "abandoned": n["abandoned"],
            "blocked": n["blocked"], "average_seconds": self.average_seconds(), "average_wait": self.average_wait(),
            "repeat_callers": self.repeat_callers(),
        }


def _real_number(number: str | None) -> str | None:
    return number if number and sum(c.isdigit() for c in number) >= REPEAT_DIGITS else None


def _share(part: int, whole: int) -> str | None:
    return f"{percent_text(part / whole)} of calls" if whole else None


def _notes(*parts: str | None) -> str | None:
    return " · ".join(p for p in parts if p) or None


def _cards(all_calls: _Tally, before_total: int, before_abandoned: int, against: str) -> list[Card]:
    n = all_calls.outcomes
    total_note, _ = change_note(all_calls.total, before_total, "call", against)
    abandoned_change, direction = change_note(n["abandoned"], before_abandoned, "call", against)
    warm = f"{percent_text(all_calls.warm / n['transferred'])} warm" if n["transferred"] else None
    wait = all_calls.average_wait()

    def count(key: str, label: str, value: int, note: str | None, tone: str = "neutral") -> Card:
        return Card(key=key, label=label, value=value, display=number_text(value), note=note, tone=tone)

    return [
        count("total", "Total calls", all_calls.total, total_note),
        count("answered", "Answered by Keeva", n["completed"], _share(n["completed"], all_calls.total)),
        count("put_through", "Put through", n["transferred"],
              _notes(_share(n["transferred"], all_calls.total), warm)),
        count("messages", "Messages taken", n["voicemail"], f"{number_text(all_calls.not_returned)} not returned"),
        count("abandoned", "Abandoned", n["abandoned"],
              _notes(_share(n["abandoned"], all_calls.total), abandoned_change),
              {1: "bad", -1: "good"}.get(direction, "neutral")),
        Card(key="wait", label="Average wait during transfer", value=wait, display=duration_text(wait),
             note=f"Longest {duration_text(all_calls.longest_wait)}" if wait is not None
             else "Not recorded for these calls"),
    ]


def _heatmap(slots: Counter[tuple[int, int]]) -> Heatmap | None:
    if not slots:
        return None
    hours = [hour for _, hour in slots]
    first, last = min(hours), max(hours)
    return Heatmap(
        title="Peak hours", rows=list(WEEKDAYS), columns=[f"{h:02}:00" for h in range(first, last + 1)],
        values=[[slots[(day, h)] for h in range(first, last + 1)] for day in range(7)])


def build_department_summary(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f = scoped_filters(req.filters, scope)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    tz = local_time.zone(ctx.time_zone)

    calls = db.execute(report_query(scope, f, period.start, period.end, [
        CallLog.department, CallLog.disposition, CallLog.transfer_warm, CallLog.returned_at,
        CallLog.duration_seconds, CallLog.transfer_wait_seconds, CallLog.started_at, CallLog.caller_id]))
    all_calls = _Tally()
    groups: dict[str, _Tally] = {}
    labels: dict[str | None, str] = {}
    slots: Counter[tuple[int, int]] = Counter()
    for department, disposition, warm, returned_at, seconds, wait, started_at, caller_id in calls:
        if department not in labels:
            labels[department] = department_cell(department, scope, ctx)
        label = labels[department]
        call = (disposition.value, warm, returned_at is not None, seconds, wait, _real_number(caller_id))
        groups.setdefault(label, _Tally()).add(*call)
        all_calls.add(*call)
        day, hour = local_slot(started_at, tz)
        slots[(day.weekday(), hour)] += 1

    before_total, before_abandoned = db.execute(report_query(scope, f, period.prev_start, period.prev_end, [
        func.count(), func.sum(case((CallLog.disposition == Disposition.abandoned, 1), else_=0))])).one()

    order = sorted(groups, key=lambda label: (label in _LAST, -groups[label].total, label))
    rows = [groups[label].row(label) for label in order]
    return ReportResult(
        key="department_summary", title="Department summary", subtitle="Calls and outcomes by department",
        organisation=ctx.organisation, generated_by=ctx.generated_by, generated_at=utcnow(),
        time_zone=ctx.time_zone, period_label=period.label, chips=filter_chips(f, period, ctx),
        cards=_cards(all_calls, before_total, before_abandoned or 0, compared_with(period)),
        bars=StackedBars(
            title="Outcomes by department", series=[Series(key=o, label=OUTCOME_LABELS[o]) for o in OUTCOMES],
            rows=[BarRow(label=row["department"], values=[row[o] for o in OUTCOMES], total=row["total"])
                  for row in rows]),
        heatmap=_heatmap(slots),
        tables=[Table(key="departments", title="By department", columns=COLUMNS, rows=rows,
                      total=all_calls.row("Total"), total_rows=len(rows), page=1, page_size=max(len(rows), 1))],
        truncated=False,
    )
