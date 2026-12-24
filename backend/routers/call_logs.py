import dataclasses
from datetime import date, timedelta
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, model_validator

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
    HungUpOut,
    MessageOut,
    MessagePage,
)
from backend.schemas.common import STRICT_INPUT, Blankable
from backend.schemas.tenant import share_mode
from backend.services import audit_service, call_recording, deliveries, delivery_history, email_service, roles
from backend.services.call_service import (
    CallLogFilters,
    contact_companies,
    contact_names,
    get_call_log,
    list_call_logs,
    scoped_query,
)
from backend.services.csv_export import csv_lines, csv_safe
from backend.services.email_domains import is_public_domain
from backend.services.imports import validators
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/call-logs", tags=["call-logs"])

EXPORT_ROW_LIMIT = 50_000
RESEND_LIMIT = "10/minute"
SHARE_LIMIT = "10/minute"
NOT_A_MEMBER = "Someone you picked isn't a member of this organisation. Only its members can receive a call."
NOT_ON_STAFF_LIST = "Someone you picked isn't in this organisation's staff list."
STAFF_SHARING_OFF = "Emailing calls to the staff directory is turned off for this organisation."
SHARE_MAX = 10  # people per email, members and staff-directory people together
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
    meetings: Annotated[bool | None, Blankable] = None,
) -> CallLogFilters:
    """The filters a person typed. ?tenant_id= isn't one of them: org_scope reads it."""
    return CallLogFilters(q, caller_id, caller_name, caller_company, reference_number,
                          disposition, date_from, date_to, flagged or None, needs_attention or None,
                          spam=spam or None, language=language, return_calls=return_calls or None, meetings=meetings or None)


@router.get("", response_model=CallLogPage)
def list_logs(
    filters: CallLogFilters = Depends(call_log_filters),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_VIEW, allow_platform=True)),
):
    items, total = list_call_logs(db, scope, filters, page, page_size)
    named = contact_names(db, items)  # the contact's name where the call has none
    companies = contact_companies(db, items)
    out = [CallLogOut.model_validate(i) for i in items]
    for row, item in zip(out, items):
        row.caller_name = row.caller_name or named.get(item.id)
        row.contact_company = companies.get(item.id)
    return CallLogPage(items=out, total=total, page=page, page_size=page_size)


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


HUNG_UP_WINDOW_MINUTES = 60
HUNG_UP_SHOWN = 20


@router.get("/hung-up", response_model=list[HungUpOut])
def list_hung_up(
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_VIEW, allow_platform=True)),
):
    """Callers who hung up early in the last hour and haven't been rung back or marked as handled, newest first.
    Likely spam and test calls are left out: nobody needs to ring those back."""
    since = utcnow() - timedelta(minutes=HUNG_UP_WINDOW_MINUTES)
    query = scoped_query(scope, CallLogFilters()).where(
        CallLog.disposition == Disposition.abandoned, CallLog.returned_at.is_(None), CallLog.is_test.is_(False),
        CallLog.spam_reason.is_(None), CallLog.started_at >= since)
    return db.scalars(query.order_by(CallLog.started_at.desc(), CallLog.id.desc()).limit(HUNG_UP_SHOWN)).all()


def _set_returned(db: Session, request: Request, scope: OrgScope, call_id: int, returned: bool) -> Response:
    # Another organisation's or department's call looks exactly like a missing one.
    call = get_call_log(db, scope, call_id, CALL_NOT_FOUND)
    # A message is returned by ringing the caller back; a caller who hung up early is handled the same way.
    if call.disposition not in (Disposition.voicemail, Disposition.abandoned):
        raise HTTPException(status.HTTP_409_CONFLICT, "This call didn't leave a message or hang up early")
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


def _log_view(db: Session, scope: OrgScope, request: Request, call: CallLog, action: str) -> None:
    """Opening a call, or reading its words, is one audit line per person per call per VIEW_WINDOW. No details: the
    line says who and which call, never what the call held. An operator's view belongs to the call's organisation."""
    if not audit_service.done_lately(db, action=action, actor_id=scope.user.id, tenant_id=call.tenant_id,
                                     call_id=call.id, window=audit_service.VIEW_WINDOW):
        audit_service.record(db, action, tenant_id=call.tenant_id, actor=scope.user, actor_role=scope.actor_role,
                             request=request, target_type="call_log", target_id=call.id)


@router.get("/{call_id}", response_model=CallLogDetail)
def call_log_detail(call_id: int, request: Request, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(org_scope(Cap.CALLS_VIEW, allow_platform=True))):
    log = get_call_log(db, scope, call_id)
    _log_view(db, scope, request, log, "call_logs.viewed")
    detail = CallLogDetail.model_validate(log)
    detail.recording = call_recording.block(log)
    detail.caller_name = detail.caller_name or contact_names(db, [log]).get(log.id)
    detail.contact_company = contact_companies(db, [log]).get(log.id)
    if not scope.can(Cap.CALLS_TRANSCRIPTS):
        # Summary, caller details and the message stay; the words of the conversation don't.
        # The caller's own words when they asked for the instructions go too: they are part of the conversation.
        detail.transcripts, detail.security_flags, detail.transcripts_hidden = [], None, True
    elif log.transcripts:
        _log_view(db, scope, request, log, "call_logs.transcript_viewed")
    db.commit()
    tenant = db.get(Tenant, log.tenant_id)
    detail.receptionist_name = tenant.receptionist_name if tenant else None
    return detail


@router.get("/{call_id}/deliveries")
def call_deliveries(call_id: int, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(org_scope(Cap.CALLS_VIEW, allow_platform=True))):
    """The emails sent, failed or skipped about this call, newest first."""
    call = get_call_log(db, scope, call_id, CALL_NOT_FOUND)
    return {"items": delivery_history.lines(db, scope, call)}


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
    sent, why = email_service.deliver_call_summary(db, tenant, call, kind="resend", actor=scope.user,
                                                   actor_role=scope.actor_role, request=request)
    if not sent:
        if why == email_service.NO_TLS:
            raise HTTPException(status.HTTP_409_CONFLICT, why)  # as the share route answers it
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


def staff_key(name: str) -> str:
    """A staff-list person's key: their name as the staff list compares names (spaces collapsed, any case), which is
    unique within an organisation."""
    return " ".join(name.split()).casefold()


def _domain(email: str) -> str:
    return email.rpartition("@")[2].lower()  # not casefold(): it turns straße.example into strasse.example


def _staff_by_key(tenant: Tenant) -> dict[str, dict]:
    """The organisation's staff list by key; the first entry wins if an old list has the same name twice."""
    found: dict[str, dict] = {}
    for person in tenant.staff_directory or []:
        if isinstance(person, dict) and isinstance(person.get("name"), str) and person["name"].strip():
            found.setdefault(staff_key(person["name"]), person)
    return found


_STAFF_PROBLEMS = {
    "no_email": "{name} has no email address in the staff list.",
    "not_ascii": "{name}'s email address has accented or non-Latin letters, so it can't be checked against this "
                 "organisation's domains.",
    "member": "{name} is a member now: pick them from the members instead.",
    "public": "{name}'s address is at a public email provider, so a call can't go there. Invite them as a member "
              "instead.",
    "domain": "{name}'s email address isn't at one of this organisation's domains, so the call can't go there.",
    "off": STAFF_SHARING_OFF,
}
# Every reason, in the order the staff-recipients route counts them (hidden).
STAFF_REASONS = ("no_email", "domain", "public", "member", "not_ascii", "off")


class _StaffGate:
    """Who on the staff list a call may be emailed to, by the organisation's staff_share_mode (settings.sharing):

    - "domains" (the default): the staff path gives nobody reach they didn't already have. The address must be at a
      domain that someone who can invite members (an Owner or Admin) already signs in with, and never at a public
      email provider. So neither editing the staff list nor a member changing their own sign-in email opens a domain.
    - "anyone": any domain, public providers included. Whoever edits the staff list then chooses where a call can go,
      which is why only settings.sharing switches it on.
    - "off", or anything else stored there: nobody.

    In every mode it is one plain (ASCII) address, and a member's own address is picked as a member instead. The mode
    is always given (the organisation's): nothing assumes one."""

    def __init__(self, db: Session, members: list[tuple[Membership, User]], mode: str | None):
        self.mode = share_mode(mode)  # fail closed
        inviters = {_domain(u.email) for m, u in members if Cap.MEMBERS_INVITE in roles.member_caps(db, m)}
        self.domains = {d for d in inviters if not is_public_domain(d)}
        self.member_emails = {u.email.lower() for _, u in members}  # every member, whatever they can do

    @staticmethod
    def _checked(person: dict) -> str | None:
        """Their one address, checked as the staff list checks it when saved: an old or hand-edited list could hold
        something else, such as two addresses or a line break, which would all go in the To line."""
        email = person.get("email")
        return validators.email(email) if isinstance(email, str) else None

    @classmethod
    def address(cls, person: dict) -> str | None:
        """The address a call goes to, ASCII only: the check turns a Unicode or punycode domain into Unicode, which
        can't be compared safely (straße.example and strasse.example)."""
        checked = cls._checked(person)
        return checked if checked is not None and checked.isascii() else None

    def reason(self, person: dict) -> str | None:
        """Why this person can't be sent a call (a key of _STAFF_PROBLEMS); None when they can."""
        if self.mode == "off":
            return "off"
        checked = self._checked(person)
        if checked is None:
            return "no_email"
        if not checked.isascii():
            return "not_ascii"
        if checked.lower() in self.member_emails:
            return "member"
        if self.mode == "anyone":
            return None
        if is_public_domain(_domain(checked)):
            return "public"
        if _domain(checked) not in self.domains:
            return "domain"
        return None

    def problem(self, person: dict) -> str | None:
        """Why this person can't be sent a call, in plain words; None when they can."""
        reason = self.reason(person)
        return None if reason is None else _STAFF_PROBLEMS[reason].format(name=person["name"])


def _no_transcript_for(names: list[str]) -> str:
    if len(names) == 1:
        return f"{names[0]} isn't a Keevah member, so they can't be sent a transcript."
    return f"{', '.join(names)} aren't Keevah members, so they can't be sent a transcript."


class StaffPick(BaseModel):
    """A staff-directory person by key, with the address the dialog showed: only a check, never where the call goes."""
    model_config = STRICT_INPUT

    key: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    email: Annotated[str, StringConstraints(min_length=1, max_length=320)]


class ShareCall(BaseModel):
    """Who to send the call to and which parts. Members by account, staff-directory people by key. Nothing else is
    taken (an address least of all)."""
    model_config = STRICT_INPUT

    user_ids: list[int] = Field(default_factory=list, max_length=SHARE_MAX)
    staff: list[StaffPick] = Field(default_factory=list, max_length=SHARE_MAX)
    details: bool = True
    summary: bool = True
    transcript: bool = False

    @model_validator(mode="after")
    def _something_to_send(self):
        if not (self.user_ids or self.staff):
            raise ValueError("Choose at least one person")
        if len(self.user_ids) + len(self.staff) > SHARE_MAX:
            raise ValueError(f"Choose up to {SHARE_MAX} people")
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


@router.get("/{call_id}/staff-recipients")
def share_staff_recipients(
    call_id: int, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_RESEND_EMAIL, allow_platform=True)),
):
    """The people on the call's own organisation's staff list a call can be emailed to (see _StaffGate), the
    organisation's mode, and how many were left out, by why (hidden: each of STAFF_REASONS; with people, they add up
    to the staff list). hidden_public is hidden["public"], kept for older dashboards. They have no Keevah account, so
    they get no link, and the transcript only while the organisation allows it (transcripts)."""
    call = _call_in_scope(db, scope, call_id)
    tenant = db.get(Tenant, call.tenant_id)
    gate = _StaffGate(db, _members(db, call.tenant_id), tenant.staff_share_mode)
    people: list[dict] = []
    hidden = dict.fromkeys(STAFF_REASONS, 0)
    for key, person in _staff_by_key(tenant).items():
        reason = gate.reason(person)
        if reason is None:
            people.append({"key": key, "name": person["name"], "email": gate.address(person)})
        else:
            hidden[reason] += 1
    return {"people": sorted(people, key=lambda p: (p["name"].casefold(), p["key"])),
            "hidden_public": hidden["public"], "mode": gate.mode, "hidden": hidden,
            "transcripts": bool(tenant.staff_transcripts)}


def _picked_staff(tenant: Tenant, picks: list[StaffPick], gate: _StaffGate) -> list[tuple[str, str]]:
    """(name, address) of each staff-list person picked, checked again now: the list or the members may have changed
    since the dialog opened. 422 for a key that isn't on this organisation's list, or a person who can't be sent the
    call; 409 when their address isn't the one the dialog showed, so a call never goes to an address the sender
    didn't see. The address is always the staff list's, never the request's. Turned off, any pick is a 422."""
    if picks and gate.mode == "off":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, STAFF_SHARING_OFF)
    staff = _staff_by_key(tenant)
    picked = [(staff_key(pick.key), pick.email) for pick in picks]
    if any(key not in staff for key, _ in picked):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, NOT_ON_STAFF_LIST)
    keys = list(dict.fromkeys(key for key, _ in picked))
    for key in keys:
        if problem := gate.problem(staff[key]):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    for key, shown in picked:
        if shown != gate.address(staff[key]):
            raise HTTPException(status.HTTP_409_CONFLICT, {
                "code": "staff_email_changed",
                "message": f"{staff[key]['name']}'s email address changed: check and send again."})
    return [(staff[key]["name"], gate.address(staff[key])) for key in keys]


@router.post("/{call_id}/share")
@limiter.limit(SHARE_LIMIT)
def share_call(
    call_id: int, body: ShareCall, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_RESEND_EMAIL, allow_platform=True)),
):
    """Emails the chosen parts of a call to members of its organisation and people on its staff list. The addresses
    come from their accounts and the staff list, never from the request, so nothing can go to an outside address;
    and only over an encrypted connection."""
    call = _call_in_scope(db, scope, call_id)
    tenant = db.get(Tenant, call.tenant_id)
    member_rows = _members(db, call.tenant_id)
    members = {u.id: (m, u) for m, u in member_rows}
    picked = list(dict.fromkeys(body.user_ids))
    if any(uid not in members for uid in picked):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, NOT_A_MEMBER)
    staff = _picked_staff(tenant, body.staff, _StaffGate(db, member_rows, tenant.staff_share_mode))
    if body.transcript:
        if not scope.can(Cap.CALLS_TRANSCRIPTS):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You can't read transcripts, so you can't send one")
        if staff and not tenant.staff_transcripts:
            outsiders = _no_transcript_for([name for name, _ in staff])
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"{outsiders} Untick Transcript, or leave them out.")
        blocked = [members[uid][1] for uid in picked if not _reads_transcripts(db, members[uid][0])]
        if blocked:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"{blocked[0].full_name} can't read transcripts. Untick Transcript, or leave them out.")
    config = email_service.resolve_smtp_config(db, tenant)
    if not config:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The call wasn't sent. {email_service.NO_SERVER}")
    if not email_service.is_encrypted(config):
        raise HTTPException(status.HTTP_409_CONFLICT, email_service.NO_TLS)

    sender = scope.user.full_name or scope.user.email
    # (address, from the staff list?, who it's for): a member gets the link to the call, a staff-list person doesn't.
    recipients = ([(members[uid][1].email, False, deliveries.member(members[uid][1])) for uid in picked]
                  + [(address, True, deliveries.staff(name)) for name, address in staff])
    sent: list[str] = []
    staff_sent: list[str] = []
    failed: list[dict[str, str]] = []
    done: set[str] = set()
    for to, from_staff_list, intended in recipients:  # one email each: nobody sees who else got it
        if to.lower() in done:  # an old staff list may give two people one address
            continue
        done.add(to.lower())
        ok, why = email_service.send_call_to_member(db, tenant, call, config, to, sender, details=body.details,
                                                    summary=body.summary,
                                                    transcript=body.transcript and (
                                                        not from_staff_list or tenant.staff_transcripts),
                                                    link=not from_staff_list, intended=intended, actor=scope.user,
                                                    actor_role=scope.actor_role, request=request)
        if ok:
            sent.append(to)
            if from_staff_list:
                staff_sent.append(to)
        else:
            failed.append({"email": to, "reason": why})
    if not sent:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"The call wasn't sent. {failed[0]['reason']}")
    parts = [p for p in ("details", "summary", "transcript") if getattr(body, p)]
    details: dict = {"to": sent, "parts": parts}
    if staff_sent:
        details["staff"] = staff_sent
    audit_service.record(db, "call_logs.shared", tenant_id=call.tenant_id, actor=scope.user,
                         actor_role=scope.actor_role, request=request,
                         target_type="call_log", target_id=call.id, details=details)
    db.commit()
    return {"sent": sent, "failed": failed}
