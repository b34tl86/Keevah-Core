"""The department summary: the owner's mockup. Six headline numbers, outcomes by department, peak hours, and a
department table with a total row. One query of plain columns, counted in one pass; nothing is decrypted."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from backend.models import CallLog, Disposition
from backend.schemas.reports import (
    BarRow,
    Card,
    Column,
    ReportRequest,
    ReportResult,
    Series,
    StackedBars,
    Table,
)
from backend.services import caller_numbers, local_time
from backend.services.call_tally import local_slot
from backend.services.reports.filters import (
    NO_DEPARTMENT_LABEL,
    OTHER_DEPARTMENTS_LABEL,
    OUTCOME_LABELS,
    card,
    change_note,
    compared_with,
    department_cell,
    duration_text,
    number_text,
    percent_text,
    report_header,
    report_query,
    resolve_period,
    round_half_up,
    scoped_filters,
    tenants_in_view,
    weekday_hour_heatmap,
)

if TYPE_CHECKING:
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

OUTCOMES = ("completed", "transferred", "voicemail", "abandoned", "blocked")  # the bars' series order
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
        self.numbers: Counter[tuple[int, str]] = Counter()

    def add(self, outcome: str, warm: bool, returned: bool, seconds: int, wait: int | None,
            number: tuple[int, str] | None) -> None:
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


def _repeat_key(db: Session, scope: OrgScope) -> Callable[[int, str | None, str | None], tuple[int, str] | None]:
    """Who a call is from, as Top and repeat callers groups it: the organisation and the number in standard form, or
    None for a number that isn't one ("anonymous", an extension). While the numbers are still being filled in, the
    caller ID is put in standard form here, with the organisation's country code."""
    if caller_numbers.ready(db):
        return lambda tenant_id, e164, _caller_id: None if e164 is None else (tenant_id, e164)
    codes = {t.id: t.country_code for t in tenants_in_view(db, scope)}
    seen: dict[tuple[int, str | None], str | None] = {}

    def number_of(tenant_id: int, _e164: str | None, caller_id: str | None) -> tuple[int, str] | None:
        if (tenant_id, caller_id) not in seen:
            seen[(tenant_id, caller_id)] = caller_numbers.normalise(caller_id, codes.get(tenant_id))
        number = seen[(tenant_id, caller_id)]
        return None if number is None else (tenant_id, number)
    return number_of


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
    return [
        card("total", "Total calls", all_calls.total, total_note),
        card("answered", "Answered by Keeva", n["completed"], _share(n["completed"], all_calls.total)),
        card("put_through", "Put through", n["transferred"],
             _notes(_share(n["transferred"], all_calls.total), warm)),
        card("messages", "Messages taken", n["voicemail"], f"{number_text(all_calls.not_returned)} not returned"),
        card("abandoned", "Abandoned", n["abandoned"],
             _notes(_share(n["abandoned"], all_calls.total), abandoned_change),
             {1: "bad", -1: "good"}.get(direction, "neutral")),
        Card(key="wait", label="Average wait during transfer", value=wait, display=duration_text(wait),
             note=f"Longest {duration_text(all_calls.longest_wait)}" if wait is not None
             else "Not recorded for these calls"),
    ]


def build_department_summary(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    tz = local_time.zone(ctx.time_zone)
    number_of = _repeat_key(db, scope)

    calls = db.execute(report_query(scope, f, period.start, period.end, [
        CallLog.department, CallLog.disposition, CallLog.transfer_warm, CallLog.returned_at,
        CallLog.duration_seconds, CallLog.transfer_wait_seconds, CallLog.started_at, CallLog.tenant_id,
        CallLog.caller_e164, CallLog.caller_id],
        zone=ctx.time_zone))
    all_calls = _Tally()
    groups: dict[str, _Tally] = {}
    labels: dict[str | None, str] = {}
    slots: Counter[tuple[int, int]] = Counter()
    for department, disposition, warm, returned_at, seconds, wait, started_at, tenant_id, e164, caller_id in calls:
        if department not in labels:
            labels[department] = department_cell(department, scope, ctx)
        label = labels[department]
        call = (disposition.value, warm, returned_at is not None, seconds, wait, number_of(tenant_id, e164, caller_id))
        groups.setdefault(label, _Tally()).add(*call)
        all_calls.add(*call)
        day, hour = local_slot(started_at, tz)
        slots[(day.weekday(), hour)] += 1

    before_total, before_abandoned = db.execute(report_query(scope, f, period.prev_start, period.prev_end, [
        func.count(), func.sum(case((CallLog.disposition == Disposition.abandoned, 1), else_=0))],
        zone=ctx.time_zone)).one()

    order = sorted(groups, key=lambda label: (label in _LAST, -groups[label].total, label))
    rows = [groups[label].row(label) for label in order]
    return ReportResult(
        key="department_summary", title="Department summary", subtitle="Calls and outcomes by department",
        **report_header(f, period, ctx),
        cards=_cards(all_calls, before_total, before_abandoned or 0, compared_with(period)),
        bars=StackedBars(
            title="Outcomes by department", series=[Series(key=o, label=OUTCOME_LABELS[o]) for o in OUTCOMES],
            rows=[BarRow(label=row["department"], values=[row[o] for o in OUTCOMES], total=row["total"])
                  for row in rows]),
        heatmap=weekday_hour_heatmap(slots),
        tables=[Table(key="departments", title="By department", columns=COLUMNS, rows=rows,
                      total=all_calls.row("Total"), total_rows=len(rows), page=1, page_size=max(len(rows), 1))],
        truncated=False,
    )
