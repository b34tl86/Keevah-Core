"""Peak hours: calls by weekday and hour on the organisation's clock. One query of start times; nothing is decrypted."""
from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from backend.models import CallLog
from backend.schemas.reports import Column, ReportRequest, ReportResult, Table
from backend.services import local_time
from backend.services.call_tally import local_slot
from backend.services.reports.filters import (
    report_header,
    report_query,
    resolve_period,
    scoped_filters,
    weekday_hour_heatmap,
)

if TYPE_CHECKING:
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
COLUMNS = [
    Column(key="hour", label="Hour", kind="text"),
    *(Column(key=key, label=key.title(), kind="int") for key in DAYS),
    Column(key="total", label="Calls", kind="int"),
]


def build_peak_hours(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    tz = local_time.zone(ctx.time_zone)

    slots: Counter[tuple[int, int]] = Counter()
    for (started_at,) in db.execute(report_query(scope, f, period.start, period.end, [CallLog.started_at],
                                                 zone=ctx.time_zone)):
        day, hour = local_slot(started_at, tz)
        slots[(day.weekday(), hour)] += 1

    hours = sorted({hour for _, hour in slots})
    rows = [{"hour": f"{hour:02}:00", **{key: slots[(i, hour)] for i, key in enumerate(DAYS)},
             "total": sum(slots[(i, hour)] for i in range(7))} for hour in range(hours[0], hours[-1] + 1)] if hours else []
    total = {"hour": "Total", **{key: sum(slots[(i, h)] for h in hours) for i, key in enumerate(DAYS)},
             "total": sum(slots.values())}
    return ReportResult(
        key="peak_hours", title="Peak hours", subtitle="Calls by weekday and hour", **report_header(f, period, ctx),
        heatmap=weekday_hour_heatmap(slots),
        tables=[Table(key="hours", title="By hour", columns=COLUMNS, rows=rows, total=total, total_rows=len(rows),
                      page=1, page_size=max(len(rows), 1))],
        truncated=False,
    )
