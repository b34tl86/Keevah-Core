import csv
import dataclasses
import io
from collections.abc import Iterator
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BeforeValidator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import ADMIN_ROLES, ALL_ROLES, get_db, require_role
from backend.models import CallLog, Disposition, User, UserRole
from backend.schemas.call_log import (
    CallLogDetail,
    CallLogOut,
    CallLogPage,
    MessageOut,
    MessagePage,
)
from backend.services import audit_service
from backend.services.call_service import (
    CallLogFilters,
    get_call_log,
    list_call_logs,
    scoped_query,
)

router = APIRouter(prefix="/api/call-logs", tags=["call-logs"])

EXPORT_ROW_LIMIT = 50_000
CSV_COLUMNS = [
    "started_at", "caller_id", "caller_name", "caller_company", "reference_number", "intent_detected",
    "disposition", "duration_seconds", "transferred_to_extension", "transfer_warm", "callback_number",
    "ai_summary", "action_items",
]


def _blank_to_none(value):
    return None if isinstance(value, str) and not value.strip() else value


# HTML forms submit every field; an empty date/select/number means "not filtered", not "invalid".
Blankable = BeforeValidator(_blank_to_none)


def call_log_filters(
    q: str | None = Query(None, max_length=200),
    caller_id: str | None = Query(None, max_length=64),
    caller_name: str | None = Query(None, max_length=200),
    caller_company: str | None = Query(None, max_length=200),
    reference_number: str | None = Query(None, max_length=100),
    disposition: Annotated[Disposition | None, Blankable] = None,
    date_from: Annotated[date | None, Blankable] = None,
    date_to: Annotated[date | None, Blankable] = None,
    tenant_id: Annotated[int | None, Blankable] = None,
) -> CallLogFilters:
    return CallLogFilters(q, caller_id, caller_name, caller_company, reference_number,
                          disposition, date_from, date_to, tenant_id)


@router.get("", response_model=CallLogPage)
def list_logs(
    filters: CallLogFilters = Depends(call_log_filters),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(require_role(ALL_ROLES)),
):
    items, total = list_call_logs(db, user, filters, page, page_size)
    return CallLogPage(items=[CallLogOut.model_validate(i) for i in items], total=total, page=page, page_size=page_size)


def _csv_safe(value) -> str:
    if value is None:
        return ""
    text = "; ".join(value) if isinstance(value, list) else str(value)
    # Spreadsheet formula injection: neutralise cells that start like a formula.
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _csv_lines(rows: list[list[str]]) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for row in [CSV_COLUMNS, *rows]:
        writer.writerow(row)
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)


@router.get("/export")
def export_logs(
    request: Request,
    filters: CallLogFilters = Depends(call_log_filters),
    db: Session = Depends(get_db),
    user: User = Depends(require_role(ADMIN_ROLES)),
):
    logs = db.scalars(scoped_query(user, filters).order_by(CallLog.started_at.desc()).limit(EXPORT_ROW_LIMIT)).all()
    # Materialise (and decrypt) before the session closes; the response streams afterwards.
    rows = [[_csv_safe(getattr(log, col)) for col in CSV_COLUMNS] for log in logs]
    # Exports take customer data out of the system, so record who exported what.
    used = {k: getattr(v, "value", v) for k, v in dataclasses.asdict(filters).items() if v is not None}
    audit_service.record(db, "call_logs.exported", actor=user, request=request, details={
        "rows": len(rows), "filters": {k: v.isoformat() if isinstance(v, date) else v for k, v in used.items()}})
    db.commit()
    filename = f"call-logs-{utcnow():%Y%m%d-%H%M%S}.csv"
    return StreamingResponse(
        _csv_lines(rows), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/messages", response_model=MessagePage)
def list_messages(
    tenant_id: Annotated[int | None, Blankable] = None,
    limit: int = Query(5, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(require_role(ALL_ROLES)),
):
    """Voicemails nobody has rung back yet, newest first."""
    unreturned = scoped_query(user, CallLogFilters(tenant_id=tenant_id)).where(
        CallLog.disposition == Disposition.voicemail, CallLog.returned_at.is_(None))
    total = db.scalar(select(func.count()).select_from(unreturned.subquery()))
    items = db.scalars(unreturned.order_by(CallLog.started_at.desc(), CallLog.id.desc()).limit(limit)).all()
    return MessagePage(items=[MessageOut.model_validate(i) for i in items], total=total)


def _message_in_scope(db: Session, user: User, call_id: int) -> CallLog:
    call = db.get(CallLog, call_id)
    # Out of scope looks exactly like missing, so a call's existence never leaks across organisations.
    if call is None or (user.role != UserRole.super_admin and call.tenant_id != user.tenant_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")
    if call.disposition != Disposition.voicemail:
        raise HTTPException(status.HTTP_409_CONFLICT, "This call didn't leave a message")
    return call


def _set_returned(db: Session, request: Request, user: User, call_id: int, returned: bool) -> Response:
    call = _message_in_scope(db, user, call_id)
    call.returned_at = utcnow() if returned else None
    audit_service.record(
        db, "call_logs.message_returned" if returned else "call_logs.message_unreturned",
        actor=user, request=request, tenant_id=call.tenant_id, target_type="call_log", target_id=call.id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{call_id}/returned", status_code=status.HTTP_204_NO_CONTENT)
def mark_returned(call_id: int, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_role(ADMIN_ROLES))):
    return _set_returned(db, request, user, call_id, True)


@router.delete("/{call_id}/returned", status_code=status.HTTP_204_NO_CONTENT)
def mark_unreturned(call_id: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_role(ADMIN_ROLES))):
    return _set_returned(db, request, user, call_id, False)


@router.get("/{call_id}", response_model=CallLogDetail)
def call_log_detail(call_id: int, db: Session = Depends(get_db), user: User = Depends(require_role(ALL_ROLES))):
    return get_call_log(db, user, call_id)
