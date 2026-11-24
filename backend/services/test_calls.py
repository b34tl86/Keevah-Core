"""The test call: Keevah rings a number or extension through the organisation's own phone line, so the admin hears
exactly what a caller hears, and the test proves the path real callers take (trunk -> route -> this organisation).

1. start(): the checks and limits (an admin rings only extensions and local UAE numbers, one test at a time, five an
   hour), then a test in "checking", audited with the number dialled.
2. run(), in the background: asks Keevah's own Asterisk (its local manager, never the organisation's PBX) for the
   trunk's endpoint and dials only when the trunk sends its calls to the stored route. Then Originate rings the
   number through that trunk; when it's answered, the call runs the organisation's real route carrying a one-off
   token in KEEVAH_TEST ("ringing", then "answered", or "no_answer" / "failed").
3. The telephony service registers the call and claims the token (claim()): the route must have brought the call to
   this organisation. The test is then "talking".
4. The call's record arrives (ingest_call -> finish()): marked as a test, never tallied; the test is "finished".
A test that stops anywhere along the way is closed by close_stuck() (every minute) once it's 10 minutes old, so it
never stays "Ringing" and never keeps the one-at-a-time slot. However a test ends (finished, no_answer, failed),
it's audited as test_call.finished with that outcome.

The token is only ever in memory here and in the Originate's Variable header: it's stored as a SHA-256 digest, and
never logged, audited or returned.
"""
import asyncio
import hashlib
import logging
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from fastapi import HTTPException, Request, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.models import CallLog, Tenant, TestCall
from backend.models.test_call import ACTIVE_STATUSES
from backend.services import audit_service
from backend.services.ami_service import AmiAuthError, AmiClient, AmiError
from backend.services.scheduler import Job

if TYPE_CHECKING:
    from backend.services.scope import OrgScope

log = logging.getLogger(__name__)

HOURLY_LIMIT = 5
STUCK_AFTER = timedelta(minutes=10)
ANSWER_GRACE_SECONDS = 10  # a synchronous Originate replies when the ring time is up; allow this much more
CALLER_ID = '"Keevah test call"'
# Each of these ends up in an AMI header (Channel, Context): full matches only, ASCII digits and names.
TARGET = re.compile(r"\+?[0-9]{2,20}")
# What an organisation's admin may ring (super admins may ring any TARGET): an extension of 2-6 digits; a UAE number
# dialled nationally (one leading 0, 8-10 digits, not a premium 0900 number); or the same from abroad (+971 or 00971,
# then the number without its 0, not 900). Anything else costs the organisation more than a test call should.
LOCAL_TARGET = re.compile(r"[0-9]{2,6}|0(?!0|900)[0-9]{7,9}|(?:\+|00)971(?!0|900)[0-9]{7,9}")
# Never rung by a test call, whoever asks: emergency numbers, as dialled or behind any number of dialling prefixes
# (+ or 00, the UAE's 971, a trunk 0), e.g. +00971999 or +9710999.
EMERGENCY_NUMBERS = frozenset({"112", "911", "999", "998", "997", "996", "000"})
DIALLING_PREFIXES = ("00", "971", "0")
WIRING_NAME = re.compile(r"[A-Za-z0-9_.\-]{1,64}")
TOKEN = re.compile(r"[A-Za-z0-9_\-]{20,128}")  # secrets.token_urlsafe(32) is 43 of these
CLAIMABLE = ("ringing", "answered")  # the dialplan can reach the telephony service before we read "answered"
FINAL = ("finished", "no_answer", "failed")

BAD_TARGET = "Enter a number or extension: 2 to 20 digits, with a + in front if needed."
EMERGENCY = "Test calls can't ring emergency numbers."
OPERATOR_ONLY = "Ask the platform operator to ring this number."
UNWIRED = "Ask the operator to enter this organisation's phone wiring first."
INACTIVE = "This organisation is switched off."
IN_PROGRESS = "A test call is already in progress."
TOO_MANY = "Up to 5 test calls an hour."
WRONG_ORGANISATION = "This line is set up for another organisation."
UNKNOWN_TOKEN = "This test call has already ended or isn't one Keevah placed."
UNCONFIRMED = "Couldn't confirm the line: try again."
NO_MANAGER = "Keevah's Asterisk manager isn't set up, so it can't place calls."
UNREACHABLE = "Couldn't reach Keevah's Asterisk."
BAD_LOGIN = "Keevah's Asterisk refused its manager user name or secret (ASTERISK_AMI_*)."
LOST_BEFORE_RINGING = "Lost the connection to Keevah's Asterisk before the phone rang."
CHECK_TIMED_OUT = "Keevah's Asterisk didn't answer in time, so no call was placed."
CANT_READ_TRUNK = "Keevah's Asterisk wouldn't show the trunk's settings: its manager user needs write = call,originate,system."
REFUSED = "Keevah's Asterisk refused to place the call."
TURNED_DOWN = "The call didn't go through: the line was busy, turned it down or couldn't be reached."
NO_REPLY = "Keevah's Asterisk didn't say how the call went."
LOST = "Lost the connection to Keevah's Asterisk while the phone was ringing."
UNEXPECTED = "Something went wrong placing the call. Try again."
UNSAFE = "The number or the phone wiring isn't in a form Keevah can dial."
STUCK = {
    "checking": "The test stopped before the phone rang. Try again.",
    "ringing": "Keevah's Asterisk never said whether the phone was answered.",
    "answered": "The phone was answered, but the call never reached the receptionist.",
    "talking": "The call's record didn't arrive within 10 minutes.",
}


@dataclass(frozen=True)
class ClaimResult:
    ok: bool
    reason: str | None = None
    waiting_test: dict | None = None  # a waiting audio test: what to play (see _waiting_test)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def emergency_number(target: str) -> bool:
    """Whether `target` is an emergency number (EMERGENCY_NUMBERS), as it is or once dialling prefixes are taken off
    in any order ("+" counts as "00"). Every prefix is tried at each step: "0000" is a trunk 0 in front of "000",
    though "00" also matches its front."""
    number = "00" + target[1:] if target.startswith("+") else target

    def check(n: str) -> bool:
        return n in EMERGENCY_NUMBERS or any(
            check(n[len(p):]) for p in DIALLING_PREFIXES if n.startswith(p) and len(n) > len(p))
    return check(number)


def local_target(target: str) -> bool:
    """Whether an organisation's admin may ring `target` (see LOCAL_TARGET)."""
    return LOCAL_TARGET.fullmatch(target) is not None


def wiring(tenant: Tenant) -> tuple[str, str] | None:
    """The organisation's (trunk, route) on Keevah's Asterisk, when both are entered."""
    trunk, route = (tenant.asterisk_trunk or "").strip(), (tenant.asterisk_context or "").strip()
    return (trunk, route) if trunk and route else None


def local_manager() -> AmiClient | None:
    """Keevah's own Asterisk manager (ASTERISK_AMI_*), never an organisation's PBX; None when it isn't set up."""
    if not settings.asterisk_ami_username:
        return None
    return AmiClient(settings.asterisk_ami_host, settings.asterisk_ami_port,
                     settings.asterisk_ami_username, settings.asterisk_ami_secret)


# ------------------------------------------------------------------ starting a test


def _active(db: Session, tenant_id: int) -> TestCall | None:
    return db.scalar(select(TestCall).where(TestCall.tenant_id == tenant_id, TestCall.status.in_(ACTIVE_STATUSES)))


def _requested_since(db: Session, tenant_id: int, since: datetime) -> int:
    return db.scalar(select(func.count(TestCall.id)).where(
        TestCall.tenant_id == tenant_id, TestCall.created_at >= since)) or 0


def start(db: Session, scope: "OrgScope", target: str, *, request: Request | None = None, purpose: str | None = None,
          department: str | None = None) -> TestCall:
    """A new test for `tenant`, in "checking"; the caller then schedules run(). purpose "waiting_audio": the call plays
    the waiting audio (`department`'s, or the organisation's) instead of reaching the receptionist. Raises
    HTTPException: 422 for a number that isn't one, an emergency number (for everyone) or an organisation without
    wiring, 403 for an admin ringing a number that isn't an extension or a local UAE one, 409 while a test is in
    progress, 429 after five in an hour."""
    tenant = scope.tenant
    if not isinstance(target, str) or not TARGET.fullmatch(target):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, BAD_TARGET)
    if emergency_number(target):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, EMERGENCY)
    if not scope.is_operator and not local_target(target):
        raise HTTPException(status.HTTP_403_FORBIDDEN, OPERATOR_ONLY)
    if not tenant.is_active:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, INACTIVE)
    if wiring(tenant) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNWIRED)
    if _active(db, tenant.id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, IN_PROGRESS)
    since = utcnow() - timedelta(hours=1)
    if _requested_since(db, tenant.id, since) >= HOURLY_LIMIT:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY)

    now = utcnow()
    test = TestCall(tenant_id=tenant.id, requested_by_user_id=scope.user.id, target=target, status="checking",
                    created_at=now, updated_at=now, purpose=purpose, department=department)
    db.add(test)
    try:
        db.flush()  # the one-active-test index: of two requests at the same moment, the second stops here
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, IN_PROGRESS) from None
    # Counted again inside this transaction, which now holds the database's write lock: a request that counted
    # before another's test was saved can't take a sixth.
    if _requested_since(db, tenant.id, since) > HOURLY_LIMIT:
        db.rollback()
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY)
    audit_service.record_in(db, scope, "test_call.requested", request=request,
                         target_type="test_call", target_id=test.id,
                         details={"target": target, **({"plays": purpose} if purpose else {})})
    db.commit()
    db.refresh(test)
    return test


# ------------------------------------------------------------------ the check before dialling, and the dial


@dataclass(frozen=True)
class _Plan:
    target: str
    trunk: str
    route: str
    ring_seconds: int


def _plan(engine, test_id: int) -> _Plan | str | None:
    """What to dial, a reason not to (str), or None when the test isn't waiting to be checked any more."""
    with Session(engine) as db:
        test = db.get(TestCall, test_id)
        if test is None or test.status != "checking":
            return None
        tenant = db.get(Tenant, test.tenant_id)
        if tenant is None or not tenant.is_active:
            return INACTIVE
        wired = wiring(tenant)
        if wired is None:
            return UNWIRED
        trunk, route = wired
        # Checked again here, right before they go into AMI headers, whatever start() let through.
        if not TARGET.fullmatch(test.target or "") or not WIRING_NAME.fullmatch(trunk) or not WIRING_NAME.fullmatch(route):
            log.error("Test call %s refused: an unsafe number or wiring name is stored", test_id)
            return UNSAFE
        if emergency_number(test.target):  # whatever start() let through
            return EMERGENCY
        return _Plan(test.target, trunk, route, tenant.ring_seconds or 25)


def _audit_end(db: Session, test: TestCall) -> None:
    """test_call.finished, however the test ended: the number, the outcome (finished, no_answer, failed) and why, or
    the call record it made. Never the token. The caller commits."""
    details = {"target": test.target, "outcome": test.status}
    if test.call_log_id is not None:
        details["call_log_id"] = test.call_log_id
    if test.detail:
        details["detail"] = test.detail
    audit_service.record(db, "test_call.finished", tenant_id=test.tenant_id, target_type="test_call",
                         target_id=test.id, details=details)


def _end(db: Session, where, new_status: str, detail: str | None, **fields) -> bool:
    """Move one test on with a conditional UPDATE (`where` picks it, in the state it's expected to be in); a final
    state is audited, once, in the same transaction. The caller commits."""
    values = {"status": new_status, "detail": detail, "updated_at": utcnow(), **fields}
    result = db.execute(update(TestCall).where(*where).values(**values).returning(TestCall.id))
    test_id = result.scalar_one_or_none()
    if test_id is not None and new_status in FINAL:
        _audit_end(db, db.get(TestCall, test_id, populate_existing=True))
    return test_id is not None


def _set(engine, test_id: int, from_statuses: tuple[str, ...], new_status: str, detail: str | None = None,
         **fields) -> bool:
    """Move the test on only from where it's expected to be, so a late reply never undoes a later step (a claim
    that already made it "talking", or the clean-up that closed it)."""
    with Session(engine) as db:
        moved = _end(db, (TestCall.id == test_id, TestCall.status.in_(from_statuses)), new_status, detail, **fields)
        db.commit()
        return moved


async def _fail(engine, test_id: int, detail: str, from_statuses: tuple[str, ...] = ("checking",)) -> None:
    await asyncio.to_thread(_set, engine, test_id, from_statuses, "failed", detail)


def _shown(name: str) -> str:
    """A route name Asterisk reported, cut down to what a route name can be before it's shown to anyone."""
    return "".join(c for c in name if c.isascii() and (c.isalnum() or c in "_.-"))[:64] or "no route"


async def _route_problem(ami: AmiClient, trunk: str, route: str) -> str | None:
    """Why the trunk can't carry this organisation's test, or None when its inbound context is the route. Only the
    endpoint's Context is read: the reply also carries the trunk's auth (with its password), which is never kept."""
    try:
        events = await ami.action_list("PJSIPShowEndpoint", Endpoint=trunk)
    except AmiError as exc:
        if "unable to retrieve endpoint" in str(exc).lower():
            return f"Asterisk has no trunk called {trunk}."
        if "connection closed" in str(exc).lower():
            return LOST_BEFORE_RINGING
        log.warning("Test call: the manager refused PJSIPShowEndpoint for %s: %s", trunk, exc)
        return CANT_READ_TRUNK
    contexts = [e.get("Context", "") for e in events if e.get("Event") == "EndpointDetail"]
    if not contexts:
        return f"Asterisk has no trunk called {trunk}."
    if contexts[0] != route:
        return f"The phone system sends this trunk's calls to {_shown(contexts[0])}, not {route}."
    return None


async def _check_and_ring(ami: AmiClient, engine, test_id: int, plan: _Plan, clock: Callable[[], float]) -> None:
    try:
        problem = await _route_problem(ami, plan.trunk, plan.route)
    except TimeoutError:
        problem = CHECK_TIMED_OUT
    except OSError:
        problem = LOST_BEFORE_RINGING
    if problem:
        await _fail(engine, test_id, problem)
        return

    token = secrets.token_urlsafe(32)
    # Saved before dialling: the call can be answered, and claimed, before Asterisk's reply reaches us.
    if not await asyncio.to_thread(_set, engine, test_id, ("checking",), "ringing", None,
                                   token_hash=token_digest(token)):
        return  # closed meanwhile
    began = clock()
    try:
        await ami.action(
            "Originate", _timeout=plan.ring_seconds + ANSWER_GRACE_SECONDS,
            Channel=f"PJSIP/{plan.target}@{plan.trunk}",
            Context=plan.route, Exten="0", Priority="1",
            Timeout=str(plan.ring_seconds * 1000),
            CallerID=CALLER_ID,
            Variable=f"KEEVAH_TEST={token}",
        )
    except AmiError as exc:
        if str(exc).strip().lower() != "originate failed":
            log.warning("Test call %s: Keevah's Asterisk refused the Originate: %s", test_id, exc)
            await _fail(engine, test_id, LOST if "connection closed" in str(exc).lower() else REFUSED, ("ringing",))
        elif clock() - began >= plan.ring_seconds - 2:  # it rang out
            await asyncio.to_thread(_set, engine, test_id, ("ringing",), "no_answer",
                                    f"Nobody answered within {plan.ring_seconds} seconds.")
        else:  # a synchronous Originate says only "failed": early means busy, declined or unreachable
            await _fail(engine, test_id, TURNED_DOWN, ("ringing",))
    except TimeoutError:
        await _fail(engine, test_id, NO_REPLY, ("ringing",))
    except OSError:
        await _fail(engine, test_id, LOST, ("ringing",))
    else:
        await asyncio.to_thread(_set, engine, test_id, ("ringing",), "answered")


async def run(test_id: int, engine, *, ami_factory: Callable[[], AmiClient | None] | None = None,
              clock: Callable[[], float] = time.monotonic) -> None:
    """The background half of a test (see the module docstring). Never raises: every way out leaves the test in
    a final state, or for the claim and the call record to move on."""
    try:
        plan = await asyncio.to_thread(_plan, engine, test_id)
        if plan is None:
            return
        if isinstance(plan, str):
            await _fail(engine, test_id, plan)
            return
        manager = (ami_factory or local_manager)()
        if manager is None:
            await _fail(engine, test_id, NO_MANAGER)
            return
        try:
            await manager.__aenter__()
        except AmiAuthError:
            log.warning("Test call %s: Keevah's Asterisk refused the manager login", test_id)
            await _fail(engine, test_id, BAD_LOGIN)
            return
        except (OSError, TimeoutError, AmiError) as exc:
            log.warning("Test call %s: Keevah's Asterisk manager can't be reached (%s)", test_id, type(exc).__name__)
            await _fail(engine, test_id, UNREACHABLE)
            return
        try:
            await _check_and_ring(manager, engine, test_id, plan, clock)
        finally:
            await manager.__aexit__(None, None, None)
    except Exception:
        log.exception("Test call %s failed unexpectedly", test_id)
        try:
            await _fail(engine, test_id, UNEXPECTED, ("checking", "ringing"))
        except Exception:
            log.exception("Test call %s: couldn't record the failure; the clean-up closes it", test_id)


# ------------------------------------------------------------------ the claim, and the call record


def claim(db: Session, token: str, tenant_id: int, call_uuid: str) -> ClaimResult:
    """The telephony service registering an answered test call (KEEVAH_TEST on its channel) for the organisation
    its route ran. Once only. A call that reached another organisation fails the test; the service hangs up on any
    refused claim."""
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        return ClaimResult(False, UNKNOWN_TOKEN)
    # Read fresh from the database: this session may hold the row from before the phone rang.
    test = db.scalar(select(TestCall).where(TestCall.token_hash == token_digest(token))
                     .execution_options(populate_existing=True))
    if test is not None and test.status == "talking" and (test.tenant_id, test.call_uuid) == (tenant_id, call_uuid):
        return ClaimResult(True, None, _waiting_test(db, test))  # the same call asking again: its answer was lost
    if test is None or test.status not in CLAIMABLE:
        return ClaimResult(False, UNKNOWN_TOKEN)
    where = (TestCall.id == test.id, TestCall.status.in_(CLAIMABLE))
    if test.tenant_id != tenant_id:
        _end(db, where, "failed", WRONG_ORGANISATION)
        db.commit()
        log.warning("Test call %s for organisation %s reached organisation %s; refused", test.id, test.tenant_id,
                    tenant_id)
        return ClaimResult(False, WRONG_ORGANISATION)
    claimed = db.execute(update(TestCall).where(*where).values(status="talking", call_uuid=call_uuid,
                                                                updated_at=utcnow()))
    db.commit()
    if claimed.rowcount != 1:
        return ClaimResult(False, UNKNOWN_TOKEN)
    return ClaimResult(True, None, _waiting_test(db, test))


def _waiting_test(db: Session, test: TestCall) -> dict | None:
    """What a waiting audio test plays: whose waiting audio, and for how long. None for Setup's test."""
    if test.purpose != "waiting_audio":
        return None
    from backend.services import waiting_audio

    tenant = db.get(Tenant, test.tenant_id)
    return {"department": test.department, "seconds": waiting_audio.test_seconds(tenant, test.department)}


def unconfirmed(db: Session, token: str, call_uuid: str) -> None:
    """A claim reached the backend but couldn't be processed: the telephony service is told no and hangs up, so the
    test ends now rather than at the clean-up. The caller has rolled back; this commits."""
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        return
    mine = TestCall.status.in_(CLAIMABLE) | ((TestCall.status == "talking") & (TestCall.call_uuid == call_uuid))
    _end(db, (TestCall.token_hash == token_digest(token), mine), "failed", UNCONFIRMED)
    db.commit()


def claimed_by(db: Session, tenant_id: int, call_uuid: str | None) -> TestCall | None:
    """The organisation's test that this call claimed, if it is one."""
    if not call_uuid:
        return None
    return db.scalar(select(TestCall).where(TestCall.call_uuid == call_uuid, TestCall.tenant_id == tenant_id))


def finish_played(db: Session, tenant_id: int, call_uuid: str) -> None:
    """A waiting audio test call has ended (it makes no call record): its test is finished. Anything else is left as
    it is. Commits."""
    moved = _end(db, (TestCall.tenant_id == tenant_id, TestCall.call_uuid == call_uuid,
                      TestCall.purpose == "waiting_audio", TestCall.status == "talking"), "finished", None)
    db.commit()
    if not moved:
        log.info("A waiting audio test call that isn't in progress reported its end; nothing to do")


def finish(db: Session, test: TestCall, log_entry: CallLog) -> None:
    """The test's call record has arrived (the caller commits): the test is finished, whatever the clean-up said
    meanwhile, since the call went the whole way."""
    test.status, test.detail, test.call_log_id, test.updated_at = "finished", None, log_entry.id, utcnow()
    _audit_end(db, test)


# ------------------------------------------------------------------ the clean-up


def close_stuck(session_factory: Callable[[], Session], now: Callable[[], datetime] = utcnow) -> int:
    """Fail every test that hasn't moved on for 10 minutes, so none stays "Ringing" or keeps the slot. Returns how
    many it closed."""
    moment = now()
    closed = 0
    with session_factory() as db:
        for state, detail in STUCK.items():
            stuck = db.scalars(select(TestCall.id).where(TestCall.status == state,
                                                         TestCall.updated_at < moment - STUCK_AFTER)).all()
            for test_id in stuck:  # one at a time, so each closed test is audited (and none that moved meanwhile)
                closed += _end(db, (TestCall.id == test_id, TestCall.status == state), "failed", detail,
                               updated_at=moment)
        db.commit()
    if closed:
        log.warning("Closed %d test call(s) stuck for more than 10 minutes", closed)
    return closed


def jobs(session_factory: Callable[[], Session]) -> list[Job]:
    return [Job("test_calls_stuck", lambda: close_stuck(session_factory), every=timedelta(minutes=1))]
