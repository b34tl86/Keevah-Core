import dataclasses
from datetime import date
from typing import Annotated

from pydantic import BaseModel, Field, model_validator

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.models import CallLog, Disposition, Membership, Tenant, User
from backend.permissions import Cap
from backend.schemas.call_log import (
    CallLogDetail,
    CallLogOut,
    CallLogPage,
    MessageOut,
    MessagePage,
)
from backend.schemas.common import Blankable
from backend.services import audit_service, email_service, roles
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
CALL_NOT_FOUND = "Call not found"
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
    flagged: Annotated[bool | None, Blankable] = None,
    needs_attention: Annotated[bool | None, Blankable] = None,
    spam: Annotated[bool | None, Blankable] = None,
    language: str | None = Query(None, pattern=r"^[a-z]{2}$"),
    return_calls: Annotated[bool | None, Blankable] = None,
) -> CallLogFilters:
    """The filters a person typed. ?tenant_id= isn't one of them: org_scope reads it."""
    return CallLogFilters(q, caller_id, caller_name, caller_company, reference_number,
                          disposition, date_from, date_to, flagged or None, needs_attention or None,
                          spam=spam or None, language=language, return_calls=return_calls or None)


@router.get("", response_model=CallLogPage)
def list_logs(
    filters: CallLogFilters = Depends(call_log_filters),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_VIEW, allow_platform=True)),
):
    items, total = list_call_logs(db, scope, filters, page, page_size)
    return CallLogPage(items=[CallLogOut.model_validate(i) for i in items], total=total, page=page, page_size=page_size)


@router.get("/export")
def export_logs(
    request: Request,
    filters: CallLogFilters = Depends(call_log_filters),
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_EXPORT, allow_platform=True)),
):
    """The calls the person could list with these filters, departments included, as CSV."""
    logs = db.scalars(scoped_query(scope, filters).order_by(CallLog.started_at.desc()).limit(EXPORT_ROW_LIMIT)).all()
    # Materialise (and decrypt) before the session closes; the response streams afterwards.
    rows = [[*(csv_safe(getattr(log, col)) for col in CSV_COLUMNS), "yes" if log.is_test else "",
             "yes" if log.flagged else "", "yes" if log.needs_attention else "",
             " ".join(log.languages or [])] for log in logs]
    # Exports take customer data out of the system, so record who exported what.
    used = {k: getattr(v, "value", v) for k, v in dataclasses.asdict(filters).items() if v is not None}
    audit_service.record_in(db, scope, "call_logs.exported", request=request, details={
        "rows": len(rows), "filters": {k: v.isoformat() if isinstance(v, date) else v for k, v in used.items()}})
    db.commit()
    filename = f"call-logs-{utcnow():%Y%m%d-%H%M%S}.csv"
    return StreamingResponse(
        csv_lines([*CSV_COLUMNS, "test_call", "asked_for_instructions", "needs_attention", "languages"], rows), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/messages", response_model=MessagePage)
def list_messages(
    limit: int = Query(5, ge=1, le=50),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_VIEW, allow_platform=True)),
):
    """Voicemails nobody has rung back yet, newest first."""
    unreturned = scoped_query(scope, CallLogFilters()).where(
        CallLog.disposition == Disposition.voicemail, CallLog.returned_at.is_(None), CallLog.is_test.is_(False))
    total = db.scalar(select(func.count()).select_from(unreturned.subquery()))
    items = db.scalars(unreturned.order_by(CallLog.started_at.desc(), CallLog.id.desc()).limit(limit).offset(offset)).all()
    return MessagePage(items=[MessageOut.model_validate(i) for i in items], total=total)


def _set_returned(db: Session, request: Request, scope: OrgScope, call_id: int, returned: bool) -> Response:
    # Another organisation's or department's call looks exactly like a missing one.
    call = get_call_log(db, scope, call_id, CALL_NOT_FOUND)
    if call.disposition != Disposition.voicemail:
        raise HTTPException(status.HTTP_409_CONFLICT, "This call didn't leave a message")
    call.returned_at = utcnow() if returned else None
    audit_service.record_in(
        db, scope, "call_logs.message_returned" if returned else "call_logs.message_unreturned",
        request=request, target_type="call_log", target_id=call.id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# No platform scope: an operator names the call's organisation (?tenant_id=), as the dashboard does.
@router.post("/{call_id}/returned", status_code=status.HTTP_204_NO_CONTENT)
def mark_returned(call_id: int, request: Request, db: Session = Depends(get_db),
                  scope: OrgScope = Depends(org_scope(Cap.CALLS_MARK_RETURNED))):
    return _set_returned(db, request, scope, call_id, True)


@router.delete("/{call_id}/returned", status_code=status.HTTP_204_NO_CONTENT)
def mark_unreturned(call_id: int, request: Request, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(org_scope(Cap.CALLS_MARK_RETURNED))):
    return _set_returned(db, request, scope, call_id, False)


@router.get("/{call_id}", response_model=CallLogDetail)
def call_log_detail(call_id: int, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(org_scope(Cap.CALLS_VIEW, allow_platform=True))):
    log = get_call_log(db, scope, call_id)
    detail = CallLogDetail.model_validate(log)
    if not scope.can(Cap.CALLS_TRANSCRIPTS):
        # Summary, caller details and the message stay; the words of the conversation don't.
        # The caller's own words when they asked for the instructions go too: they are part of the conversation.
        detail.transcripts, detail.security_flags, detail.transcripts_hidden = [], None, True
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
    call = get_call_log(db, scope, call_id, CALL_NOT_FOUND)  # out of scope looks exactly like missing
    tenant = db.get(Tenant, call.tenant_id)
    sent, why = email_service.deliver_call_summary(db, tenant, call)
    if not sent:
        raise HTTPException(status.HTTP_409_CONFLICT if why in (email_service.NO_RECIPIENT, email_service.NO_SERVER)
                            else status.HTTP_502_BAD_GATEWAY, f"The summary wasn't sent. {why}")
    audit_service.record(db, "call_logs.email_resent", tenant_id=call.tenant_id, actor=scope.user,
                         actor_role=scope.actor_role, request=request,
                         target_type="call_log", target_id=call.id, details={"to": tenant.notification_email})
    db.commit()
    return {"to": tenant.notification_email}


def _call_in_scope(db: Session, scope: OrgScope, call_id: int) -> CallLog:
    return get_call_log(db, scope, call_id, CALL_NOT_FOUND)  # out of scope looks exactly like missing


def _members(db: Session, tenant_id: int) -> list[tuple[Membership, User]]:
    """The organisation's members who can sign in now: active, invite accepted, account on."""
    return list(db.execute(
        select(Membership, User).join(User, Membership.user_id == User.id)
        .where(Membership.tenant_id == tenant_id, Membership.is_active.is_(True),
               Membership.accepted_at.is_not(None), User.is_active.is_(True))
        .order_by(User.full_name, User.email)).all())


def _reads_transcripts(db: Session, membership: Membership) -> bool:
    return Cap.CALLS_TRANSCRIPTS in roles.member_caps(db, membership)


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
    return [{"user_id": u.id, "name": u.full_name, "email": u.email, "can_read_transcripts": _reads_transcripts(db, m)}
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
        blocked = [members[uid][1] for uid in picked if not _reads_transcripts(db, members[uid][0])]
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
    audit_service.record(db, "call_logs.shared", tenant_id=call.tenant_id, actor=scope.user,
                         actor_role=scope.actor_role, request=request,
                         target_type="call_log", target_id=call.id, details={"to": sent, "parts": parts})
    db.commit()
    return {"sent": sent, "failed": failed}
