import dataclasses
from datetime import date
from typing import Annotated

from pydantic import BaseModel, Field, model_validator

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from backend.database import utcnow
from backend.dependencies import ADMIN_ROLES, ALL_ROLES, get_db, org_scope, require_role
from backend.middleware.rate_limit import limiter
from backend.models import CallLog, Disposition, Membership, Tenant, User, UserRole
from backend.permissions import FULL_ACCESS_ROLES, Cap
from backend.schemas.call_log import (
    CallLogDetail,
    CallLogOut,
    CallLogPage,
    MessageOut,
    MessagePage,
)
from backend.schemas.common import Blankable
from backend.services import audit_service, email_service
from backend.services.call_service import (
    CallLogFilters,
    get_call_log,
    list_call_logs,
    scoped_query,
)
from backend.services.csv_export import csv_lines, csv_safe
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/call-logs", tags=["call-logs"])

EXPORT_ROW_LIMIT = 50_000
RESEND_LIMIT = "10/minute"
SHARE_LIMIT = "10/minute"
NOT_A_MEMBER = "Someone you picked isn't a member of this organisation. Only its members can receive a call."
CSV_COLUMNS = [
    "started_at", "caller_id", "caller_name", "caller_company", "reference_number", "intent_detected",
    "disposition", "duration_seconds", "transferred_to_extension", "transfer_warm", "callback_number",
    "ai_summary", "action_items",
]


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
    flagged: Annotated[bool | None, Blankable] = None,
) -> CallLogFilters:
    return CallLogFilters(q, caller_id, caller_name, caller_company, reference_number,
                          disposition, date_from, date_to, tenant_id, flagged or None)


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


@router.get("/export")
def export_logs(
    request: Request,
    filters: CallLogFilters = Depends(call_log_filters),
    db: Session = Depends(get_db),
    user: User = Depends(require_role(ADMIN_ROLES)),
):
    logs = db.scalars(scoped_query(user, filters).order_by(CallLog.started_at.desc()).limit(EXPORT_ROW_LIMIT)).all()
    # Materialise (and decrypt) before the session closes; the response streams afterwards.
    rows = [[*(csv_safe(getattr(log, col)) for col in CSV_COLUMNS), "yes" if log.is_test else "",
             "yes" if log.flagged else ""] for log in logs]
    # Exports take customer data out of the system, so record who exported what.
    used = {k: getattr(v, "value", v) for k, v in dataclasses.asdict(filters).items() if v is not None}
    audit_service.record(db, "call_logs.exported", actor=user, request=request, details={
        "rows": len(rows), "filters": {k: v.isoformat() if isinstance(v, date) else v for k, v in used.items()}})
    db.commit()
    filename = f"call-logs-{utcnow():%Y%m%d-%H%M%S}.csv"
    return StreamingResponse(
        csv_lines([*CSV_COLUMNS, "test_call", "asked_for_instructions"], rows), media_type="text/csv; charset=utf-8",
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
        CallLog.disposition == Disposition.voicemail, CallLog.returned_at.is_(None), CallLog.is_test.is_(False))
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
    log = get_call_log(db, user, call_id)
    detail = CallLogDetail.model_validate(log)
    tenant = db.get(Tenant, log.tenant_id)
    detail.receptionist_name = tenant.receptionist_name if tenant else None
    return detail


@router.post("/{call_id}/email")
@limiter.limit(RESEND_LIMIT)
def resend_summary_email(
    call_id: int, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_RESEND_EMAIL, allow_platform=True)),
):
    """Emails the call's summary to the organisation's recipient again, now, whatever its email trigger says. Says
    why when it can't; a failed send is in the audit log, as after a call."""
    call = db.scalar(select(CallLog).options(selectinload(CallLog.transcripts)).where(CallLog.id == call_id))
    # Out of scope looks exactly like missing.
    if call is None or (scope.tenant_id is not None and call.tenant_id != scope.tenant_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")
    tenant = db.get(Tenant, call.tenant_id)
    sent, why = email_service.deliver_call_summary(db, tenant, call)
    if not sent:
        raise HTTPException(status.HTTP_409_CONFLICT if why in (email_service.NO_RECIPIENT, email_service.NO_SERVER)
                            else status.HTTP_502_BAD_GATEWAY, f"The summary wasn't sent. {why}")
    audit_service.record(db, "call_logs.email_resent", actor=scope.user, request=request, tenant_id=call.tenant_id,
                         target_type="call_log", target_id=call.id, details={"to": tenant.notification_email})
    db.commit()
    return {"to": tenant.notification_email}


def _call_in_scope(db: Session, scope: OrgScope, call_id: int) -> CallLog:
    call = db.scalar(select(CallLog).options(selectinload(CallLog.transcripts)).where(CallLog.id == call_id))
    if call is None or (scope.tenant_id is not None and call.tenant_id != scope.tenant_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")  # out of scope looks exactly like missing
    return call


def _members(db: Session, tenant_id: int) -> list[tuple[Membership, User]]:
    """The organisation's members who can sign in now: active, invite accepted, account on."""
    return list(db.execute(
        select(Membership, User).join(User, Membership.user_id == User.id)
        .where(Membership.tenant_id == tenant_id, Membership.is_active.is_(True),
               Membership.accepted_at.is_not(None), User.is_active.is_(True))
        .order_by(User.full_name, User.email)).all())


def _reads_transcripts(membership: Membership) -> bool:
    return membership.role in FULL_ACCESS_ROLES or bool(membership.can_read_transcripts)


class ShareCall(BaseModel):
    user_ids: list[int] = Field(min_length=1, max_length=10)
    details: bool = True
    summary: bool = True
    transcript: bool = False

    @model_validator(mode="after")
    def _something_to_send(self):
        if not (self.details or self.summary or self.transcript):
            raise ValueError("Choose at least one part of the call to send")
        return self


@router.get("/{call_id}/recipients")
def share_recipients(
    call_id: int, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_RESEND_EMAIL, allow_platform=True)),
):
    """Who a call can be emailed to: the members of the call's own organisation, nobody else."""
    call = _call_in_scope(db, scope, call_id)
    return [{"user_id": u.id, "name": u.full_name, "email": u.email, "can_read_transcripts": _reads_transcripts(m)}
            for m, u in _members(db, call.tenant_id)]


@router.post("/{call_id}/share")
@limiter.limit(SHARE_LIMIT)
def share_call(
    call_id: int, body: ShareCall, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_RESEND_EMAIL, allow_platform=True)),
):
    """Emails the chosen parts of a call to members of its organisation. The addresses come from their accounts,
    never from the request, so nothing can go to an outside address; and only over an encrypted connection."""
    call = _call_in_scope(db, scope, call_id)
    members = {u.id: (m, u) for m, u in _members(db, call.tenant_id)}
    picked = list(dict.fromkeys(body.user_ids))
    if any(uid not in members for uid in picked):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, NOT_A_MEMBER)
    if body.transcript:
        if not scope.can(Cap.CALLS_TRANSCRIPTS):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You can't read transcripts, so you can't send one")
        blocked = [members[uid][1] for uid in picked if not _reads_transcripts(members[uid][0])]
        if blocked:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"{blocked[0].full_name} can't read transcripts. Untick Transcript, or leave them out.")
    tenant = db.get(Tenant, call.tenant_id)
    config = email_service.resolve_smtp_config(db, tenant)
    if not config:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The call wasn't sent. {email_service.NO_SERVER}")
    if not email_service.is_encrypted(config):
        raise HTTPException(status.HTTP_409_CONFLICT, email_service.NO_TLS)

    sender = scope.user.full_name or scope.user.email
    sent: list[str] = []
    failed: list[dict[str, str]] = []
    for uid in picked:  # one email each: nobody sees who else got it
        to = members[uid][1].email
        ok, why = email_service.send_call_to_member(db, tenant, call, config, to, sender, details=body.details,
                                                    summary=body.summary, transcript=body.transcript)
        if ok:
            sent.append(to)
        else:
            failed.append({"email": to, "reason": why})
    if not sent:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"The call wasn't sent. {failed[0]['reason']}")
    parts = [p for p in ("details", "summary", "transcript") if getattr(body, p)]
    audit_service.record(db, "call_logs.shared", actor=scope.user, request=request, tenant_id=call.tenant_id,
                         target_type="call_log", target_id=call.id, details={"to": sent, "parts": parts})
    db.commit()
    return {"sent": sent, "failed": failed}
