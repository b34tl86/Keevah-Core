"""Staff acting on a call in progress from the dashboard: send it to the fallback extension (issue #16), or take it to
their own extension (issue #17).

The call is rung through first: the caller is connected only once someone answers, and otherwise stays with the
receptionist, who offers to take a message. One person at a time; the organisation must have it switched on.
"""
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, StrictBool, StringConstraints
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.models import CallLog, Disposition, Membership, Tenant
from backend.permissions import Cap
from backend.schemas.common import STRICT_INPUT
from backend.services import audit_service, caller_data, contacts, telephony_control
from backend.services.phone_numbers import e164
from backend.services.live_calls import registry
from backend.services.phone_numbers import dial_string, national, uae_number
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/live-calls", tags=["live-calls"])

TAKE_OVER_LIMIT = "20/minute"
CALL_ENDED = "This call has ended."
ON_A_MEETING = "This call is a meeting now."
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
    if live.get("status") == "meeting":
        raise HTTPException(status.HTTP_409_CONFLICT, ON_A_MEETING)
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
        "can_meet": allowed and tenant.meetings_enabled and scope.can(Cap.CALLS_MEETINGS),
        "can_meet_outside": (allowed and tenant.meetings_enabled and tenant.dial_out_enabled
                             and scope.can(Cap.CALLS_MEETINGS_OUTSIDE)),
        "meetings_enabled": bool(tenant.meetings_enabled),
        "meeting_max_people": tenant.meetings_max_people,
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
    live = [(call, e164(call.get("caller_id"), tenant.country_code)) for call in registry.active(scope.tenant_id, scope.departments)]
    opted_out = caller_data.opted_out_numbers(db, tenant.id, [n for _, n in live if n])  # one look-up for all
    for call, number in live:
        entry: dict = {"contact_name": None, "contact_company": None, "calls_this_week": None, "open_messages": None}
        if number is not None:
            contact = contacts.by_number(db, tenant.id, number)
            entry["contact_name"] = contact.name if contact is not None else None
            if contact is not None and contact.company and number not in opted_out:
                entry["contact_company"] = contact.company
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
    if live.get("status") == "meeting":
        raise HTTPException(status.HTTP_409_CONFLICT, ON_A_MEETING)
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


# ------------------------------------------------------------------ meetings (#57)

MEETINGS_OFF = "Meetings are off for this organisation. An admin can turn them on in Settings → Receptionist."
MEETING_ENDED = "This meeting has ended."
DIAL_OUT_OFF = "Dialling out is off for this organisation. An admin can turn it on in Settings → Receptionist."
MEETING_FAILURES = {
    "busy": (status.HTTP_409_CONFLICT, "Someone is already bringing a person into this call. Try again in a moment."),
    "unavailable": (status.HTTP_409_CONFLICT,
                    "This line can't hold meetings yet. An admin needs to finish the meetings upgrade on the phone "
                    "system (see the admin guide)."),
    "off": (status.HTTP_409_CONFLICT, MEETINGS_OFF),
    "no_extension": (status.HTTP_409_CONFLICT, NO_EXTENSION),
    "unreachable": FAILURES["unreachable"],
}
MEETING_FAILED = (status.HTTP_502_BAD_GATEWAY, "That didn't work. Try again in a moment.")
NOTES_FAILED = "Keeva couldn't join. The meeting carries on."
NOT_TAKING_NOTES = "Keeva isn't taking notes."


def _meeting_failure(result: str, *, was_meeting: bool = True, max_people: int = 0, gone: str = MEETING_ENDED) -> None:
    """Raise the dashboard's answer to a telephony result that isn't one of the route's own."""
    if result in ("ended", "not_found"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, gone if was_meeting else CALL_ENDED)
    if result == "full":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"This meeting already has {max_people} people, the most it can have.")
    code, message = MEETING_FAILURES.get(result, MEETING_FAILED)
    raise HTTPException(code, message)


def _meeting_call(db: Session, scope: OrgScope, call_uuid: str) -> tuple[dict, Tenant]:
    """The call and its organisation, when this person may act on a meeting there: the call is live and theirs to see,
    and live calls and meetings are switched on."""
    live = next((c for c in registry.active(scope.tenant_id, scope.departments) if c["call_uuid"] == call_uuid), None)
    if live is None:  # ended, or another organisation's or department's: the same answer
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    tenant = db.get(Tenant, live["tenant_id"])
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
    if not tenant.allow_live_transfer:
        raise HTTPException(status.HTTP_409_CONFLICT, TRANSFER_OFF)
    if not tenant.meetings_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, MEETINGS_OFF)
    return live, tenant


def _meeting_card(live: dict) -> dict:
    if live.get("status") != "meeting" or not live.get("meeting"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, MEETING_ENDED)
    return live["meeting"]


class MeetingPerson(BaseModel):
    model_config = STRICT_INPUT

    kind: Literal["staff", "department", "outside"]
    name: Annotated[str, StringConstraints(max_length=80)] | None = None
    department: Annotated[str, StringConstraints(max_length=50)] | None = None
    number: Annotated[str, StringConstraints(max_length=40)] | None = None
    notes: bool = False  # Take notes: Keeva joins the room as note-taker when this call becomes a meeting


def _target(tenant: Tenant, body: MeetingPerson) -> dict:
    """Who to ring, as the telephony service wants it. 422 for a name, department or number that isn't there."""
    if body.kind == "staff":
        person = next((p for p in tenant.staff_directory or [] if p.get("name") == body.name), None)
        if person is None or not person.get("extension"):
            raise HTTPException(422, "That person isn't on the staff list.")
        return {"kind": "staff", "dial": person["extension"], "label": person["name"][:80]}
    if body.kind == "department":
        dial = (tenant.department_extensions or {}).get(body.department or "")
        if not dial:
            raise HTTPException(422, "That department isn't set up.")
        return {"kind": "department", "dial": dial, "label": body.department}
    e164 = uae_number(body.number)
    if e164 is None:
        raise HTTPException(422, "Enter a UAE mobile or landline number.")
    return {"kind": "outside", "dial": dial_string(e164, tenant.outside_line_prefix or ""), "label": national(e164),
            "number": e164}


@router.get("/meeting-choices")
def meeting_choices(scope: OrgScope = Depends(org_scope(Cap.CALLS_MEETINGS))):
    """Who can be brought into a meeting, by name only: never an extension, an email or a number."""
    tenant = scope.tenant
    return {
        "staff": [{"name": p["name"], "department": p.get("department")}
                  for p in tenant.staff_directory or [] if p.get("name") and p.get("extension")],
        "departments": [{"key": key, "name": key} for key, ext in (tenant.department_extensions or {}).items() if ext],
        "outside": scope.can(Cap.CALLS_MEETINGS_OUTSIDE) and bool(tenant.dial_out_enabled),
    }


@router.post("/{call_uuid}/meeting/people")
@limiter.limit(TAKE_OVER_LIMIT)
async def meeting_add(
    call_uuid: str, body: MeetingPerson, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_MEETINGS, allow_platform=True)),
):
    """Ring someone and bring them into this call, turning it into a meeting if it isn't one. {"result": "added" |
    "no_answer" | "declined" | "host_no_answer", "label"}. On a call Keeva is handling, your own phone rings first
    (409 {"code": "no_extension"} with none); one person at a time converts it."""
    if body.kind == "outside":
        scope.require(Cap.CALLS_MEETINGS_OUTSIDE)
    live, tenant = _meeting_call(db, scope, call_uuid)
    was_meeting = live.get("status") == "meeting"
    if body.kind == "outside" and not tenant.dial_out_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, DIAL_OUT_OFF)
    target = _target(tenant, body)
    who = _who(scope)
    host_extension = None
    claimed = False
    notes = body.notes and not was_meeting  # a meeting already going has its switch
    if not was_meeting:
        membership = _membership(db, scope, tenant.id)
        host_extension = (membership.extension or "").strip() if membership is not None else ""
        if not host_extension:
            raise HTTPException(status.HTTP_409_CONFLICT, NO_EXTENSION)
        _call, holder = registry.claim(call_uuid, who)
        if _call is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, CALL_ENDED)
        if holder:
            raise HTTPException(status.HTTP_409_CONFLICT, f"{holder} is already bringing someone in.")
        claimed = True
    try:
        result = await telephony_control.meeting_add(
            call_uuid, by=who, user_id=scope.user.id, host_extension=host_extension, target=target,
            ring_seconds=tenant.ring_seconds or 25, notes=notes)
    finally:
        if claimed:
            registry.release(call_uuid)
    result, _, note = result.partition(":")  # "added:notes_failed": the person was added, Keeva couldn't join
    ok = result in ("added", "no_answer", "declined", "host_no_answer")
    if ok and not was_meeting and result != "host_no_answer":
        _audit(db, scope, tenant, "meetings.started", request=request, target_type="call",
                                target_id=call_uuid, details={"kind": target["kind"], "label": target["label"]})
    _audit(db, scope, tenant, "meetings.person_added", request=request, target_type="call", target_id=call_uuid,
        outcome="success" if result in ("added", "no_answer", "declined") else "failure",
        details={"kind": target["kind"], "label": target["label"], "result": result})
    db.commit()
    if ok and notes and result != "host_no_answer":
        _audit(db, scope, tenant, "meetings.notes_on", request=request, target_type="call", target_id=call_uuid,
               outcome="failure" if note else "success", details={"result": "failed" if note else "started"})
        db.commit()
    if ok:
        answer = {"result": result, "label": target["label"]}
        if notes and result != "host_no_answer":
            answer["notes"] = "failed" if note else "started"
        return answer
    _meeting_failure(result, was_meeting=was_meeting, max_people=tenant.meetings_max_people)


async def _drop(db: Session, scope: OrgScope, tenant: Tenant, request: Request, call_uuid: str, person_id: str, *,
                details: dict | None = None, gone: str) -> dict:
    result = await telephony_control.meeting_drop(call_uuid, person_id, by=_who(scope), user_id=scope.user.id)
    _audit(db, scope, tenant, "meetings.person_dropped", request=request, target_type="call",
                            target_id=call_uuid, outcome="success" if result == "dropped" else "failure",
                            details=details or {"person_id": person_id})
    db.commit()
    if result == "dropped":
        return {"result": "dropped"}
    _meeting_failure(result, gone=gone)


@router.delete("/{call_uuid}/meeting/people/{person_id}")
@limiter.limit(TAKE_OVER_LIMIT)
async def meeting_drop(
    call_uuid: str, request: Request, person_id: Annotated[str, Path(pattern=r"^[0-9a-f]{8}$")],
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_MEETINGS, allow_platform=True)),
):
    """Take one person out of the meeting. {"result": "dropped"}; 404 when they have already left."""
    live, tenant = _meeting_call(db, scope, call_uuid)
    _meeting_card(live)
    return await _drop(db, scope, tenant, request, call_uuid, person_id, gone="That person has already left.")


@router.post("/{call_uuid}/meeting/leave")
@limiter.limit(TAKE_OVER_LIMIT)
async def meeting_leave(
    call_uuid: str, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_MEETINGS, allow_platform=True)),
):
    """Leave the meeting you are in. {"result": "dropped"}; 404 when you aren't in it."""
    live, tenant = _meeting_call(db, scope, call_uuid)
    mine = next((p for p in _meeting_card(live).get("people", [])
                 if p.get("user_id") == scope.user.id and p.get("state") in ("in", "ringing")), None)
    if mine is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "You're not in this meeting.")
    return await _drop(db, scope, tenant, request, call_uuid, mine["id"], details={"left": True}, gone=MEETING_ENDED)


@router.post("/{call_uuid}/meeting/end")
@limiter.limit(TAKE_OVER_LIMIT)
async def meeting_end(
    call_uuid: str, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_MEETINGS, allow_platform=True)),
):
    """End the meeting for everyone, the caller included. {"result": "ended"}."""
    live, tenant = _meeting_call(db, scope, call_uuid)
    _meeting_card(live)
    result = await telephony_control.meeting_end(call_uuid, by=_who(scope))
    _audit(db, scope, tenant, "meetings.ended", request=request, target_type="call", target_id=call_uuid,
                            outcome="success" if result == "ended" else "failure", details={"result": result})
    db.commit()
    if result == "ended":
        return {"result": "ended"}
    _meeting_failure(result)


class MeetingNotes(BaseModel):
    model_config = STRICT_INPUT

    on: StrictBool


@router.post("/{call_uuid}/meeting/notes")
@limiter.limit(TAKE_OVER_LIMIT)
async def meeting_notes(
    call_uuid: str, body: MeetingNotes, request: Request, db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.CALLS_MEETINGS, allow_platform=True)),
):
    """Keeva takes notes in the meeting (on) or stops (off). {"result": "started" | "already" | "stopped"}. Starting
    waits for her to join the room (up to a minute); 409 "Keeva couldn't join" when she can't, and the meeting carries
    on."""
    live, tenant = _meeting_call(db, scope, call_uuid)
    _meeting_card(live)
    result = await telephony_control.meeting_notes(call_uuid, body.on, by=_who(scope))
    good = ("started", "already") if body.on else ("stopped",)
    _audit(db, scope, tenant, "meetings.notes_on" if body.on else "meetings.notes_off", request=request,
           target_type="call", target_id=call_uuid, outcome="success" if result in good else "failure",
           details={"result": result})
    db.commit()
    if result in good:
        return {"result": result}
    if result == "not_found":
        raise HTTPException(status.HTTP_404_NOT_FOUND, MEETING_ENDED if body.on else NOT_TAKING_NOTES)
    if result == "off":
        raise HTTPException(status.HTTP_409_CONFLICT, MEETINGS_OFF)
    if body.on and result == "unavailable":
        raise HTTPException(status.HTTP_409_CONFLICT, NOTES_FAILED)
    if body.on and result in ("timeout", "failed"):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, NOTES_FAILED)
    _meeting_failure(result)


def _audit(db: Session, scope: OrgScope, tenant: Tenant, action: str, **kw) -> None:
    """A meeting line in the call's organisation, also for a platform operator (whose scope has none)."""
    audit_service.record(db, action, tenant_id=tenant.id, actor=scope.user, actor_role=scope.actor_role, **kw)
