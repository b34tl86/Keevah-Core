"""Messages and missed calls: every message taken and every call that hung up, one row each, and whether each message
was returned. Plain columns only; nothing is decrypted."""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session

from backend.models import CallLog, Disposition
from backend.schemas.reports import Column, ReportRequest, ReportResult, Table
from backend.services.reports.call_detail import over_limit, page_window
from backend.services.reports.filters import (
    OUTCOME_LABELS,
    card,
    department_cell,
    report_header,
    report_query,
    resolve_period,
    scoped_filters,
    shown_number,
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


def count_messages(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> int:
    """The calls the report keeps: messages and hang-ups the filters match, narrowed as the build narrows them."""
    f = scoped_filters(req.filters, scope, ctx.people_departments)
    outcomes = [o for o in (f.outcomes or OUTCOMES) if o in OUTCOMES]
    if not outcomes:
        return 0
    period = resolve_period(f, ctx.time_zone, ctx.today)
    asked = f.model_copy(update={"outcomes": outcomes})
    return db.scalar(report_query(scope, asked, period.start, period.end, [func.count()])) or 0


def build_messages_and_missed(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult:
    f = scoped_filters(req.filters, scope, ctx.people_departments)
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
        rows = [{
            "started_at": started_at, "caller_id": shown_number(caller_id, f), "caller_name": caller_name,
            "department": department_cell(department, scope, ctx), "outcome": OUTCOME_LABELS[disposition.value],
            "callback_number": shown_number(callback_number, f), "duration_seconds": seconds,
            "returned": returned_at is not None if disposition == Disposition.voicemail else None,
            "returned_at": returned_at,
        } for started_at, caller_id, caller_name, department, disposition, callback_number, seconds, returned_at
            in page]
    return ReportResult(
        key="messages_and_missed", title="Messages and missed calls", subtitle="Messages taken and calls that hung up",
        **report_header(f, period, ctx),
        cards=[card("messages", "Messages taken", messages or 0),
               card("not_returned", "Not returned", not_returned or 0),
               card("abandoned", "Abandoned", abandoned or 0)],
        tables=[Table(key="calls", title="Calls", columns=COLUMNS, rows=rows, total_rows=total, page=first,
                      page_size=size)],
        truncated=over_limit(total, ctx),
    )
