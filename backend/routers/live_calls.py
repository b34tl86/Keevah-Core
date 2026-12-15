"""Staff acting on a call in progress from the dashboard: send it to the fallback extension (issue #16), or take it to
their own extension (issue #17).

The call is rung through first: the caller is connected only once someone answers, and otherwise stays with the
receptionist, who offers to take a message. One person at a time; the organisation must have it switched on.
"""
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.models import CallLog, Disposition, Membership, Tenant
from backend.permissions import Cap
from backend.schemas.common import STRICT_INPUT
from backend.services import audit_service, contacts, telephony_control
from backend.services.phone_numbers import e164
from backend.services.live_calls import registry
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/live-calls", tags=["live-calls"])

TAKE_OVER_LIMIT = "20/minute"
CALL_ENDED = "This call has ended."
# The telephony service's answers, in the dashboard's words. put_through and no_answer are results, not errors.
FAILURES = {
    "busy": (status.HTTP_409_CONFLICT,
             "Keeva is already putting this call through, or it's ending. Try again in a moment."),
    "unavailable": (status.HTTP_409_CONFLICT,
                    "This line can't put calls through from the dashboard. Check the organisation's phone system "
                    "settings."),
    "not_found": (status.HTTP_404_NOT_FOUND, CALL_ENDED),
    "ended": (status.HTTP_404_NOT_FOUND, CALL_ENDED),
    "unreachable": (status.HTTP_503_SERVICE_UNAVAILABLE,
                    "Couldn't reach the telephony service, so the call wasn't moved. Check System health."),
}
FAILED = (status.HTTP_502_BAD_GATEWAY, "The call couldn't be put through. Keeva is still with the caller.")


def _who(scope: OrgScope) -> str:
    user = scope.user
    return " ".join((user.full_name or user.email or "A colleague").split())[:80]


@router.post("/{call_uuid}/transfer-fallback")
@limiter.limit(TAKE_OVER_LIMIT)
async def transfer_to_fallback(
    call_uuid: str, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_TAKE_OVER, allow_platform=True)),
):
    """Send this call in progress to the organisation's fallback extension. {"result": "put_through"} once someone
    answered and the caller is with them; {"result": "no_answer"} when nobody did (Keeva carries on)."""
    live = next((c for c in registry.active(scope.tenant_id, scope.departments) if c["call_uuid"] == call_uuid), None)
    if live is None:  # ended, or another organisation's: the same answer
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    tenant = db.get(Tenant, live["tenant_id"])
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    if not tenant.allow_live_transfer:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Sending live calls to the fallback is off for this organisation. An admin can turn it on "
                            "in Settings → Departments.")
    extension = (tenant.ai_fallback_extension or "").strip()
    if not extension:
        raise HTTPException(status.HTTP_409_CONFLICT, "This organisation has no fallback extension set.")
    who = _who(scope)
    _call, holder = registry.claim(call_uuid, who)
    if _call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    if holder:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{holder} is already putting this call through.")

    result = await telephony_control.put_through(call_uuid, extension, by=who, reason="fallback",
                                                 ring_seconds=tenant.ring_seconds or 25)
    if result != "put_through":
        registry.release(call_uuid)
    audit_service.record(
        db, "live_call.transferred_to_fallback", actor=scope.user, actor_role=scope.actor_role, request=request,
        tenant_id=tenant.id,
        outcome="success" if result == "put_through" else "failure", target_type="call", target_id=call_uuid,
        details={"extension": extension, "result": result})
    db.commit()
    if result in ("put_through", "no_answer"):
        return {"result": result, "extension": extension}
    code, message = FAILURES.get(result, FAILED)
    raise HTTPException(code, message)


TRANSFER_OFF = "Taking live calls is off for this organisation. An admin can turn it on in Settings → Departments."
NO_EXTENSION = {"code": "no_extension", "message": "Add your extension first, so Keeva knows which phone to ring."}


def _membership(db: Session, scope: OrgScope, tenant_id: int) -> Membership | None:
    """The person's own membership of the call's organisation (operators have none)."""
    if scope.is_operator:
        return None
    return db.scalar(select(Membership).where(Membership.tenant_id == tenant_id,
                                              Membership.user_id == scope.user.id))


@router.get("/options")
def live_call_options(db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(Cap.DASHBOARD_VIEW))):
    """What this person may do with a call in progress in this organisation, for the call's dialog: send it to the
    fallback, take it to their own extension (and which one they have)."""
    tenant = scope.tenant
    allowed = bool(tenant.allow_live_transfer)
    fallback = (tenant.ai_fallback_extension or "").strip() or None
    membership = _membership(db, scope, tenant.id)
    return {
        "allow_live_transfer": allowed,
        "can_send_to_fallback": allowed and fallback is not None and scope.can(Cap.CALLS_TAKE_OVER),
        "fallback_extension": fallback if scope.can(Cap.CALLS_TAKE_OVER) else None,
        "can_take": allowed and membership is not None and scope.can(Cap.CALLS_TAKE),
        "extension": membership.extension if membership is not None else None,
        "destinations": _destinations(tenant) if allowed and scope.can(Cap.CALLS_TAKE_OVER) else [],
    }


def _destinations(tenant: Tenant) -> list[dict]:
    """Where a call may be sent from the dashboard besides the fallback: each department's extension, then each
    person on the staff list. One entry per extension and name, in the order the organisation keeps them."""
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for name, extension in (tenant.department_extensions or {}).items():
        if str(extension).strip() and (name, extension) not in seen:
            seen.add((name, extension))
            out.append({"name": name, "extension": str(extension).strip(), "kind": "department"})
    for person in tenant.staff_directory or []:
        extension, name = str(person.get("extension") or "").strip(), str(person.get("name") or "").strip()
        if extension and name and (name, extension) not in seen:
            seen.add((name, extension))
            out.append({"name": name, "extension": extension, "kind": "person"})
    return out


class SendOn(BaseModel):
    model_config = STRICT_INPUT

    extension: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,15}$")]


@router.post("/{call_uuid}/send-on")
@limiter.limit(TAKE_OVER_LIMIT)
async def send_on(
    call_uuid: str, body: SendOn, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_TAKE_OVER, allow_platform=True)),
):
    """Send this call in progress to a department or person the organisation keeps (not any number): the extension
    rings, and the caller is put through once someone answers. Results as for the fallback: "put_through" or
    "no_answer"."""
    live = next((c for c in registry.active(scope.tenant_id, scope.departments) if c["call_uuid"] == call_uuid), None)
    if live is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    tenant = db.get(Tenant, live["tenant_id"])
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    if not tenant.allow_live_transfer:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Sending live calls on is off for this organisation. An admin can turn it on in "
                            "Settings → Departments.")
    if body.extension not in {d["extension"] for d in _destinations(tenant)}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "Choose a department or person from the list.")
    who = _who(scope)
    _call, holder = registry.claim(call_uuid, who)
    if _call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    if holder:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{holder} is already putting this call through.")
    result = await telephony_control.put_through(call_uuid, body.extension, by=who, reason="sent",
                                                 ring_seconds=tenant.ring_seconds or 25)
    if result != "put_through":
        registry.release(call_uuid)
    audit_service.record(
        db, "live_call.sent_on", actor=scope.user, actor_role=scope.actor_role, request=request, tenant_id=tenant.id,
        outcome="success" if result == "put_through" else "failure", target_type="call", target_id=call_uuid,
        details={"extension": body.extension, "result": result})
    db.commit()
    if result in ("put_through", "no_answer"):
        return {"result": result, "extension": body.extension}
    code, message = FAILURES.get(result, FAILED)
    raise HTTPException(code, message)


@router.get("/context")
def live_call_context(db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(Cap.DASHBOARD_VIEW))):
    """What the organisation already knows about each caller on a live call, for the reception view: the saved
    contact's name, how many calls they made in the last 7 days (this one not counted) and how many of their messages
    nobody has returned. The counts only for people who may read the call log; a withheld number has none."""
    tenant = scope.tenant
    can_read_calls = scope.can(Cap.CALLS_VIEW)
    since = utcnow() - timedelta(days=7)
    result: dict[str, dict] = {}
    for call in registry.active(scope.tenant_id, scope.departments):
        number = e164(call.get("caller_id"), tenant.country_code)
        entry: dict = {"contact_name": None, "calls_this_week": None, "open_messages": None}
        if number is not None:
            contact = contacts.by_number(db, tenant.id, number)
            entry["contact_name"] = contact.name if contact is not None else None
            if can_read_calls:
                mine = (CallLog.tenant_id == tenant.id, CallLog.caller_e164 == number, CallLog.is_test.is_(False))
                entry["calls_this_week"] = db.scalar(select(func.count()).select_from(CallLog).where(
                    *mine, CallLog.started_at >= since,
                    or_(CallLog.call_uuid.is_(None), CallLog.call_uuid != call["call_uuid"]))) or 0
                entry["open_messages"] = db.scalar(select(func.count()).select_from(CallLog).where(
                    *mine, CallLog.disposition == Disposition.voicemail, CallLog.returned_at.is_(None))) or 0
        result[call["call_uuid"]] = entry
    return result


@router.post("/{call_uuid}/take")
@limiter.limit(TAKE_OVER_LIMIT)
async def take_call(
    call_uuid: str, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_TAKE, allow_platform=True)),
):
    """Take this call in progress to your own extension: it rings, and the caller is put through once you answer.
    {"result": "put_through"} or {"result": "no_answer"} (Keeva carries on). One person at a time: whoever else
    presses it gets 409 "Already taken by Name". With no extension of your own here: 409 {"code": "no_extension"}."""
    live = next((c for c in registry.active(scope.tenant_id, scope.departments) if c["call_uuid"] == call_uuid), None)
    if live is None:  # ended, or another organisation's: the same answer
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    tenant = db.get(Tenant, live["tenant_id"])
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    if not tenant.allow_live_transfer:
        raise HTTPException(status.HTTP_409_CONFLICT, TRANSFER_OFF)
    membership = _membership(db, scope, tenant.id)
    extension = (membership.extension or "").strip() if membership is not None else ""
    if not extension:
        raise HTTPException(status.HTTP_409_CONFLICT, NO_EXTENSION)
    who = _who(scope)
    _call, holder = registry.claim(call_uuid, who)
    if _call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    if holder:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Already taken by {holder}.")

    role = scope.role.name if scope.role is not None else "Operator"
    result = await telephony_control.put_through(call_uuid, extension, by=f"{who} ({role})"[:80], reason="taken",
                                                 ring_seconds=tenant.ring_seconds or 25)
    if result != "put_through":
        registry.release(call_uuid)
    audit_service.record(
        db, "live_call.taken", actor=scope.user, actor_role=scope.actor_role, request=request, tenant_id=tenant.id,
        outcome="success" if result == "put_through" else "failure", target_type="call", target_id=call_uuid,
        details={"extension": extension, "result": result})
    db.commit()
    if result in ("put_through", "no_answer"):
        return {"result": result, "extension": extension}
    code, message = FAILURES.get(result, FAILED)
    raise HTTPException(code, message)
