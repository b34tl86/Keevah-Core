"""Endpoints for the local telephony service. Never expose /internal through the reverse proxy."""
import asyncio
import logging
import secrets

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.dependencies import get_db
from backend.middleware.rate_limit import limiter
from backend.models import CallLog, Disposition, NameSound, Tenant
from backend.schemas.call_log import CallLogIngest, CallLogOut
from backend.schemas.internal import (
    CallerContextRequest,
    DialOutRequest,
    DialOutResult,
    LiveCallUpdate,
    ScreenCall,
    ScreenResult,
    StaffPerson,
    TelephonyConfig,
    TestCallClaim,
    TestCallClaimOut,
    TestCallFinished,
)
from backend.database import utcnow
from backend.services import (
    ai_models,
    ai_notice,
    audit_service,
    call_blocking,
    caller_data,
    caller_numbers,
    contacts,
    gemini_key,
    return_calls,
    returning_callers,
    staff_pins,
    test_calls,
    transfer_audio,
    transfer_notes,
    waiting_audio,
    webhooks,
)
from backend.services.phone_numbers import dial_string, uae_number
from backend.services.call_service import ingest_call
from backend.services.calendar import booking as calendar_booking
from backend.services.instructions import spoken_instructions
from backend.services.email_service import (
    send_call_summary_job,
    send_transfer_notes_job,
    send_meeting_notes_job,
    send_return_call_message_job,
)
from backend.services.knowledge import providers
from backend.services.knowledge.index import (
    embed_question,
    has_knowledge,
    search_in_thread,
)
from backend.services.live_calls import registry


def verify_internal(request: Request) -> None:
    supplied = request.headers.get("X-Internal-Secret", "")
    client_host = request.client.host if request.client else ""
    if client_host not in settings.internal_allowed_clients or not secrets.compare_digest(
        supplied.encode(), settings.internal_api_secret.encode()
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Forbidden")


log = logging.getLogger(__name__)
SEARCH_EMBED_SECONDS = 2.5
PASSAGE_CHARS = 4000  # a full 400-word chunk is about 2,200-2,800 characters: room to spare, never cut short

router = APIRouter(prefix="/internal", dependencies=[Depends(verify_internal)], include_in_schema=False)


def _active_tenant(db: Session, tenant_id: int) -> Tenant:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None or not tenant.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tenant not found or inactive")
    return tenant


def _staff_list(tenant: Tenant) -> list[dict]:
    """The staff list for a call. Someone saved before a rule tightened is left out (and logged) rather than failing
    the whole call's settings, which would send every call to the fallback extension and recognise nobody."""
    people = []
    for person in tenant.staff_directory or []:
        try:
            entry = StaffPerson.model_validate(
                {k: person.get(k) for k in ("name", "extension", "department") if k in person}).model_dump()
            entry["send_notes"] = transfer_notes.telephony_person_mode(tenant, person)
            people.append(entry)
        except ValueError:
            log.warning("Tenant %s: leaving a staff list entry the telephony service can't read out of the call's "
                        "settings", tenant.id)
    return people


def _returning_caller(db: Session, tenant: Tenant, caller: str | None) -> dict | None:
    """Who a call's caller ID belongs to (issue #41). A failure here never costs the call its settings."""
    if not caller:
        return None
    try:
        return returning_callers.context(db, tenant, caller)
    except Exception:
        log.exception("Tenant %s: couldn't look up a returning caller", tenant.id)
        return None


def _name_sounds(db: Session, tenant: Tenant) -> list[dict]:
    """How the organisation says some names (#68), in the order the Contacts page lists them."""
    return [{"name": s.name, "say_as": s.say_as} for s in db.scalars(
        select(NameSound).where(NameSound.tenant_id == tenant.id).order_by(func.lower(NameSound.name))
        .limit(contacts.MAX_NAME_SOUNDS))]


def _return_call(db: Session, tenant: Tenant, caller: str | None) -> dict | None:
    """The colleague who missed-called this caller (#58). A failure here never costs the call its settings."""
    if not caller:
        return None
    try:
        return return_calls.match(db, tenant, caller)
    except Exception:
        log.exception("Tenant %s: couldn't look up a return call", tenant.id)
        return None


def _records(db: Session, tenant: Tenant, caller: str | None) -> bool:
    """Whether this call is recorded (#32): recording is on, callers hear a notice that says so (whatever route got
    the organisation here), and the caller isn't on the do-not-record list (#37), so no file of theirs is ever made.
    A failed lookup records nothing: the call itself goes on."""
    if not tenant.call_recording_enabled or not ai_notice.tells_recorded(tenant):
        return False
    try:
        return not caller_data.is_opted_out(db, tenant.id, caller_numbers.normalise(caller, tenant.country_code))
    except Exception:
        log.exception("Tenant %s: couldn't check the do-not-record list; this call isn't recorded", tenant.id)
        return False


@router.get("/config/{tenant_id}", response_model=TelephonyConfig)
@limiter.exempt
def telephony_config(tenant_id: int, request: Request, caller: str | None = Query(None, max_length=200),
                     db: Session = Depends(get_db)):
    tenant = _active_tenant(db, tenant_id)
    models = ai_models.get_models(db)
    notice = ai_notice.for_tenant(tenant, models.live_model) if tenant.ai_notice_enabled else None
    return TelephonyConfig(
        tenant_id=tenant.id, tenant_name=tenant.name, ai_persona_prompt=spoken_instructions(tenant.ai_persona_prompt),
        ai_voice=tenant.ai_voice or "Aoede",
        receptionist_name=tenant.receptionist_name,
        noise_reduction=tenant.noise_reduction is not False,
        english_summaries=tenant.english_summaries is not False,
        time_zone=tenant.time_zone or "UTC",
        opening_hours=tenant.opening_hours,
        ai_fallback_extension=tenant.ai_fallback_extension,
        department_extensions=tenant.department_extensions or {},
        department_options={
            name: {
                "transfer": option.get("transfer", "warm"),
                "ring": option.get("ring", "department"),
                **({"hours_mode": option["hours_mode"]} if option.get("hours_mode", "office") != "office" else {}),
                **({"opening_hours": option["opening_hours"]} if option.get("opening_hours") is not None else {}),
                **({"after_hours_reasons": option["after_hours_reasons"]} if option.get("after_hours_reasons") else {}),
                **({"backup_number": option["backup_number"]} if option.get("backup_number") else {}),
                **transfer_notes.telephony_department(tenant, name),
            }
            for name, option in ((n, (tenant.department_options or {}).get(n) or {})
                                 for n in tenant.department_extensions or {})},
        staff_directory=_staff_list(tenant),
        staff_extension_length=tenant.staff_extension_length,
        staff_strip_prefixes=list(tenant.staff_strip_prefixes or []),
        staff_match_caller_name=bool(tenant.staff_match_caller_name),
        dial_out_enabled=bool(tenant.dial_out_enabled), outside_line_prefix=tenant.outside_line_prefix or "",
        contacts=[{"name": c.name, "number": c.number} for c in contacts.listed(db, tenant.id, contacts.DIALLABLE)]
        if tenant.dial_out_enabled else [],
        name_sounds=_name_sounds(db, tenant),
        meetings_enabled=bool(tenant.meetings_enabled), meetings_max_people=tenant.meetings_max_people or 6,
        meetings_notes_minutes=60 if tenant.meetings_notes_minutes is None else tenant.meetings_notes_minutes,
        meeting_notice_key=ai_notice.meeting_notice_key(tenant.ai_voice or ai_notice.DEFAULT_VOICE, models.live_model)
        if tenant.meetings_enabled else None,
        recording={"enabled": _records(db, tenant, caller),
                   "excluded_departments": list(tenant.call_recording_excluded_departments or [])},
        frustration_detection=tenant.frustration_detection is not False,
        frustration_action="transfer" if tenant.frustration_action == "transfer" else "offer",
        press_zero_enabled=bool(tenant.press_zero_enabled),
        after_hours_press_zero_department=tenant.after_hours_press_zero_department,
        ring_seconds=tenant.ring_seconds, max_call_minutes=tenant.max_call_minutes,
        silence_prompt_seconds=tenant.silence_prompt_seconds, silence_hangup_seconds=tenant.silence_hangup_seconds,
        live_model=models.live_model, summary_model=models.summary_model,
        summary_fallback_model=models.summary_fallback_model, gemini_api_key=gemini_key.current(db) or None,
        has_knowledge=has_knowledge(db, tenant.id),
        ai_notice_text=notice.text if notice else None, ai_notice_key=notice.key if notice else None,
        waiting_audio=transfer_audio.with_classes(
            tenant, waiting_audio.telephony_config(db, tenant, models.live_model)),
        booking=calendar_booking.telephony_config(db, tenant),
        returning_caller=_returning_caller(db, tenant, caller),
        return_call=_return_call(db, tenant, caller),
    )


@router.get("/knowledge/{tenant_id}/search")
@limiter.exempt
async def knowledge_search(tenant_id: int, request: Request, q: str = Query("", max_length=500),
                           db: Session = Depends(get_db)):
    _active_tenant(db, tenant_id)
    if not q.strip():
        return {"passages": []}
    if not has_knowledge(db, tenant_id):
        return {"passages": []}
    db.close()  # give the pooled connection back: the embedder can be slow, and others need the pool
    try:
        vector = await asyncio.wait_for(embed_question(providers.question_embedder(), q.strip()), SEARCH_EMBED_SECONDS)
    except TimeoutError:
        log.warning("Knowledge search embedding timed out for tenant %s", tenant_id)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Knowledge search timed out") from None
    if vector is None:
        return {"passages": []}
    found = await search_in_thread(db.get_bind(), tenant_id, vector)
    return {"passages": [
        {"text": p.text[:PASSAGE_CHARS], "source": p.source_title, "locator": p.locator[:300], "kind": p.kind}
        for p in found]}


@router.post("/calls/live", status_code=status.HTTP_202_ACCEPTED)
@limiter.exempt
def live_call_update(body: LiveCallUpdate, request: Request, db: Session = Depends(get_db)):
    if body.status == "ended":
        registry.end(body.call_uuid)
        return {"accepted": True}
    starting = not registry.has(body.call_uuid)
    fields = body.model_dump(exclude={"call_uuid", "tenant_id"})
    if body.started_at is not None:
        fields["started_at"] = body.started_at.isoformat()
    if body.meeting is not None:
        fields["meeting"] = body.meeting.model_dump(mode="json")
    if body.status == "transferring":
        # The reception view turns a waiting caller amber, then red, at this organisation's times.
        tenant = db.get(Tenant, body.tenant_id)
        if tenant is not None:
            fields["wait_amber_seconds"] = tenant.wait_amber_seconds
            fields["wait_red_seconds"] = tenant.wait_red_seconds
    registry.upsert(body.call_uuid, body.tenant_id, **fields)
    if starting:
        _call_started(db, body)
    return {"accepted": True}


def _call_started(db: Session, body: LiveCallUpdate) -> None:
    """Webhooks (#40): call.started, the first time the telephony service tells us about a call. Never for a test
    call from Setup. A failure is logged and never fails the update."""
    try:
        # Nor for a blocked caller (issue #35): the screen logged it, and it never reached the receptionist.
        blocked = db.scalar(select(CallLog.id).where(CallLog.call_uuid == body.call_uuid,
                                                     CallLog.disposition == Disposition.blocked))
        if blocked is None and test_calls.claimed_by(db, body.tenant_id, body.call_uuid) is None:
            webhooks.notify_call_started(db, body.tenant_id, body.call_uuid, started_at=body.started_at,
                                         caller_number=body.caller_id, caller_name=body.caller_name)
            db.commit()
    except Exception:
        log.exception("Couldn't queue the call.started webhook for a call of tenant %s", body.tenant_id)
        db.rollback()


def _call_stored(db: Session, call) -> None:
    """Webhooks (#40): call.ended, and message.taken or call.transferred when they apply. The call is already saved:
    a failure here is logged and never loses it."""
    try:
        webhooks.notify_call_stored(db, call)
        db.commit()
    except Exception:
        log.exception("Couldn't queue the webhooks for call %s", call.id)
        db.rollback()


def _meeting_ended_alone(db: Session, tenant_id: int, call) -> None:
    """A meeting that ended by itself (the last person left, or the line was lost) has no End click to audit it, so
    the ingest does (#57). One that was ended on purpose was audited by the End route. Never loses the call."""
    meeting = call.meeting
    if call.kind != "meeting" or not meeting or meeting.get("end_reason") == "ended":
        return
    try:
        audit_service.record(db, "meetings.ended", tenant_id=tenant_id, target_type="call", target_id=call.call_uuid,
                             details={"reason": meeting["end_reason"], "people": len(meeting["people"])})
        db.commit()
    except Exception:
        log.exception("Couldn't audit the end of meeting %s", call.call_uuid)
        db.rollback()


@router.post("/caller-context")
@limiter.exempt
def caller_context(body: CallerContextRequest, db: Session = Depends(get_db)):
    """Confirm a caller's spoken name on a shared/landline number without exposing unconfirmed names (#80)."""
    tenant = _active_tenant(db, body.tenant_id)
    return returning_callers.confirm_shared_caller(db, tenant, body.caller_id, body.given_name)


@router.post("/calls/ingest", response_model=CallLogOut, status_code=status.HTTP_201_CREATED)
@limiter.exempt
def ingest(
    tenant_id: int,
    body: CallLogIngest,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    _active_tenant(db, tenant_id)
    log, created = ingest_call(db, tenant_id, body)
    if not created:
        response.status_code = status.HTTP_200_OK
    else:
        _call_stored(db, log)
        _meeting_ended_alone(db, tenant_id, log)
        background_tasks.add_task(send_call_summary_job, tenant_id, log.id, db.get_bind())
        if (log.return_call or {}).get("outcome") == "message":
            background_tasks.add_task(send_return_call_message_job, tenant_id, log.id, db.get_bind())
        if log.kind == "meeting" and (log.meeting or {}).get("notes"):
            background_tasks.add_task(send_meeting_notes_job, tenant_id, log.id, db.get_bind())
        # Notes due after a transfer (#74): to the person asked for, or the department's people set to get them.
        due = list(dict.fromkeys((a.get("department"), a.get("person"), a.get("notes_yes") is True)
                                 for a in log.transfer_attempts or []
                                 if a.get("notes_due") and (a.get("department") or a.get("person"))
                                 and not a.get("dialled")))
        if due:
            background_tasks.add_task(send_transfer_notes_job, tenant_id, log.id, due, db.get_bind())
    if body.call_uuid:
        registry.end(body.call_uuid)
    return log


@router.post("/test-calls/claim", response_model=TestCallClaimOut, response_model_exclude_unset=True)
@limiter.exempt
def claim_test_call(body: TestCallClaim, request: Request, db: Session = Depends(get_db)):
    """The telephony service registering an answered test call. Refused: it hangs up on the call."""
    try:
        result = test_calls.claim(db, body.token, body.tenant_id, body.call_uuid)
    except Exception:
        # Never let a test call through unconfirmed: its route might be another organisation's.
        log.exception("Test call claim couldn't be processed; the call will be hung up")
        db.rollback()
        test_calls.unconfirmed(db, body.token, body.call_uuid)
        result = test_calls.ClaimResult(False, test_calls.UNCONFIRMED)
    if result.waiting_test is not None:  # only a waiting audio test says what to play
        return TestCallClaimOut(ok=result.ok, reason=result.reason, waiting_test=result.waiting_test)
    return TestCallClaimOut(ok=result.ok, reason=result.reason)


@router.post("/test-calls/finished", status_code=status.HTTP_204_NO_CONTENT)
@limiter.exempt
def finished_test_call(body: TestCallFinished, request: Request, db: Session = Depends(get_db)):
    """A waiting audio test call has ended: it makes no call record, so this finishes its test."""
    test_calls.finish_played(db, body.tenant_id, body.call_uuid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/dial-out", response_model=DialOutResult)
@limiter.exempt
def dial_out(body: DialOutRequest, request: Request, db: Session = Depends(get_db)):
    """A recognised member of staff keyed in their PIN to dial an outside number. Checked here, not by the telephony
    service, which never holds a PIN's hash. On a right PIN the number is saved to the contact list (or counted on its
    contact) and the dial-out audited; the telephony service then puts the caller through to `dial`."""
    tenant = _active_tenant(db, body.tenant_id)
    if not tenant.dial_out_enabled:
        return DialOutResult(ok=False, reason="off")
    number = uae_number(body.number)
    if number is None:
        return DialOutResult(ok=False, reason="bad_number")
    if body.staff not in staff_pins.staff_names(tenant):
        return DialOutResult(ok=False, reason="no_pin")
    outcome = staff_pins.verify(db, tenant.id, body.staff, body.pin, utcnow())
    if outcome != "ok":
        if outcome in ("wrong_pin", "locked_now"):
            audit_service.record(db, "staff.pin_failed", tenant_id=tenant.id, outcome="failure",
                                 details={"person": body.staff, "call_uuid": body.call_uuid})
        if outcome == "locked_now":
            audit_service.record(db, "staff.pin_locked", tenant_id=tenant.id, outcome="failure",
                                 details={"person": body.staff})
        db.commit()
        return DialOutResult(ok=False, reason="locked" if outcome == "locked_now" else outcome)
    contact = contacts.record_dialled(db, tenant.id, number, body.name, body.staff, utcnow())
    audit_service.record(db, "call.dialled_out", tenant_id=tenant.id,
                         details={"person": body.staff, "number": number, "contact": contact,
                                  "call_uuid": body.call_uuid})
    db.commit()
    return DialOutResult(ok=True, dial=dial_string(number, tenant.outside_line_prefix or ""), number=number,
                         contact=contact)


@router.post("/calls/screen", response_model=ScreenResult, response_model_exclude_none=True)
@limiter.exempt
def screen_call(body: ScreenCall, request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """Spam and robocall blocking (issue #35): asked by the telephony service for every new call, before the AI
    answers. A blocked call is logged here and never reaches the AI; what the caller gets is the organisation's
    choice. A message that isn't recorded yet is recorded now, and this caller is hung up on instead."""
    tenant = _active_tenant(db, body.tenant_id)
    decision = call_blocking.screen(db, tenant, caller_id=body.caller_id, caller_name=body.caller_name,
                                    call_uuid=body.call_uuid, live_model=ai_models.get_models(db).live_model)
    db.commit()
    if decision.unrecorded is not None:
        notice = decision.unrecorded
        background_tasks.add_task(ai_notice.ensure_audio, notice.text, notice.voice, notice.model)
    if not decision.blocked:
        return ScreenResult(blocked=False)
    return ScreenResult(blocked=True, action=decision.action, message_key=decision.message_key,
                        fallback_extension=decision.fallback_extension)
