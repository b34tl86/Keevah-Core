"""Messages and missed calls: every message taken and every call that hung up, one row each, and whether each message
was returned. Plain columns only; nothing is decrypted."""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import CallLog, Disposition
from backend.schemas.reports import Card, Column, ReportRequest, ReportResult, Table
from backend.services.reports.call_detail import over_limit, page_window
from backend.services.reports.filters import (
    OUTCOME_LABELS,
    department_cell,
    filter_chips,
    mask_number,
    number_text,
    report_query,
    resolve_period,
    scoped_filters,
)

if TYPE_CHECKING:
    from backend.services.reports.registry import ReportContext
    from backend.services.scope import OrgScope

OUTCOMES = (Disposition.voicemail, Disposition.abandoned)

COLUMNS = [
    Column(key="started_at", label="Date and time", kind="datetime"),
    Column(key="caller_id", label="Caller number", kind="text"),
    Column(key="caller_name", label="Caller name", kind="text"),
    Column(key="department", label="Department", kind="text"),
    Column(key="outcome", label="Outcome", kind="text"),
    Column(key="callback_number", label="Callback number", kind="text"),
    Column(key="duration_seconds", label="Length", kind="duration"),
    Column(key="returned", label="Returned", kind="bool"),
    Column(key="returned_at", label="Returned at", kind="datetime"),
]


def _card(key: str, label: str, value: int) -> Card:
    return Card(key=key, label=label, value=value, display=number_text(value))


def build_messages_and_missed(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f = scoped_filters(req.filters, scope)
    period = resolve_period(f, ctx.time_zone, ctx.today)
    outcomes = [o for o in (f.outcomes or OUTCOMES) if o in OUTCOMES]
    first, size = page_window(req, ctx)
    total = messages = not_returned = abandoned = 0
    rows: list[dict] = []
    if outcomes:
        asked = f.model_copy(update={"outcomes": outcomes})
        message = CallLog.disposition == Disposition.voicemail
        total, messages, not_returned, abandoned = db.execute(report_query(scope, asked, period.start, period.end, [
            func.count(), func.sum(case((message, 1), else_=0)),
            func.sum(case((and_(message, CallLog.returned_at.is_(None)), 1), else_=0)),
            func.sum(case((CallLog.disposition == Disposition.abandoned, 1), else_=0))])).one()
        page = db.execute(report_query(scope, asked, period.start, period.end, [
            CallLog.started_at, CallLog.caller_id, CallLog.caller_name, CallLog.department, CallLog.disposition,
            CallLog.callback_number, CallLog.duration_seconds, CallLog.returned_at])
            .order_by(CallLog.started_at.desc(), CallLog.id.desc()).offset((first - 1) * size).limit(size))
        shown = mask_number if f.mask_numbers else (lambda number: number)
        rows = [{
            "started_at": started_at, "caller_id": shown(caller_id), "caller_name": caller_name,
            "department": department_cell(department, scope, ctx), "outcome": OUTCOME_LABELS[disposition.value],
            "callback_number": shown(callback_number), "duration_seconds": seconds,
            "returned": returned_at is not None if disposition == Disposition.voicemail else None,
            "returned_at": returned_at,
        } for started_at, caller_id, caller_name, department, disposition, callback_number, seconds, returned_at
            in page]
    return ReportResult(
        key="messages_and_missed", title="Messages and missed calls", subtitle="Messages taken and calls that hung up",
        organisation=ctx.organisation, generated_by=ctx.generated_by, generated_at=utcnow(),
        time_zone=ctx.time_zone, period_label=period.label, chips=filter_chips(f, period, ctx),
        cards=[_card("messages", "Messages taken", messages or 0),
               _card("not_returned", "Not returned", not_returned or 0),
               _card("abandoned", "Abandoned", abandoned or 0)],
        tables=[Table(key="calls", title="Calls", columns=COLUMNS, rows=rows, total_rows=total, page=first,
                      page_size=size)],
        truncated=over_limit(total),
    )
