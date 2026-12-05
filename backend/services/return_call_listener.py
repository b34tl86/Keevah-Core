"""Return calls (#58): one AMI `Cdr` connection per organisation, kept up by a supervisor in the process that runs the
timed jobs. Missed outbound calls are stored; everything else about a call record is dropped.

A refused sign-in is never retried: the phone system may block the server's address after a few of them. The listener
stops, the link is marked `stopped` with the reason, and it stays so until someone presses Reconnect or changes the
credentials (both call `clear_stop`)."""
import asyncio
import logging
import socket
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta

from cryptography.fernet import InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import OutboundCall, ReturnCallLink, Tenant
from backend.services import alerts
from backend.services.alerts import Observation
from backend.services.ami_events import (
    SIGN_IN_REFUSED,
    AmiEventReader,
    MalformedCdr,
    OutboundRules,
    parse_cdr,
)
from backend.services.ami_service import AmiAuthError, AmiError, _is_blocked_ip
from backend.services.crypto import decrypt_secret

log = logging.getLogger(__name__)

CONNECTING, CONNECTED, RECONNECTING, STOPPED = "connecting", "connected", "reconnecting", "stopped"
BACKOFF = (5, 15, 60, 300)  # seconds between tries after a drop; the last one repeats
STABLE_AFTER = timedelta(minutes=5)  # a link up this long has earned a fresh backoff
RECONCILE_EVERY = 60.0
PING_EVERY = 60.0
NO_RECORDS_WARNING = "No call records from the phone system yet. Check that the manager user can read call records."
NOT_ALLOWED = "This address is not allowed for PBX connections"
PASSWORD_UNREADABLE = "The stored manager password could not be read. Enter it again under Settings → Phone system."
_DAY = timedelta(hours=24)

Key = tuple[str, int, str, str]  # pbx_host, pbx_port, ami_username, ami_password_enc


# ------------------------------------------------------------------ link state

def set_state(db: Session, tenant_id: int, state: str, detail: str | None = None) -> None:
    link = db.get(ReturnCallLink, tenant_id)
    if link is None:
        link = ReturnCallLink(tenant_id=tenant_id, state=state, detail=detail, events_24h=0)
        db.add(link)
    link.state, link.detail, link.updated_at = state, detail, utcnow()
    db.commit()


def clear_stop(db: Session, tenant_id: int) -> None:
    """A stopped link goes back to connecting, for the supervisor's next round to start. Doesn't commit."""
    link = db.get(ReturnCallLink, tenant_id)
    if link is not None and link.state == STOPPED:
        link.state, link.detail, link.updated_at = CONNECTING, None, utcnow()


def status(db: Session, tenant: Tenant, now: datetime | None = None) -> dict:
    """The fields of ReturnCallStatusOut."""
    if not tenant.return_calls_enabled:
        return {"enabled": False, "state": "off", "detail": None, "last_event_at": None, "events_24h": 0,
                "no_records_warning": None}
    now = now or utcnow()
    link = db.get(ReturnCallLink, tenant.id)
    if link is None:
        return {"enabled": True, "state": CONNECTING, "detail": None, "last_event_at": None, "events_24h": 0,
                "no_records_warning": None}
    recent = link.last_event_at is not None and now - link.last_event_at <= _DAY
    quiet_since = max(link.updated_at, link.last_event_at or link.updated_at)
    silent = link.state == CONNECTED and now - quiet_since >= _DAY
    return {"enabled": True, "state": link.state, "detail": link.detail, "last_event_at": link.last_event_at,
            "events_24h": link.events_24h if recent else 0, "no_records_warning": NO_RECORDS_WARNING if silent else None}


# ------------------------------------------------------------------ database work (always run in a thread)

def _key_of(tenant: Tenant) -> Key:
    return tenant.pbx_host, tenant.pbx_port, tenant.ami_username, tenant.ami_password_enc


def _wanted(session_factory: Callable[[], Session]) -> dict[int, Key]:
    with session_factory() as db:
        rows = db.execute(
            select(Tenant, ReturnCallLink.state)
            .outerjoin(ReturnCallLink, ReturnCallLink.tenant_id == Tenant.id)
            .where(Tenant.is_active.is_(True), Tenant.return_calls_enabled.is_(True))).all()
        return {t.id: _key_of(t) for t, state in rows
                if t.pbx_host and t.ami_username and state != STOPPED}


def _observations(session_factory: Callable[[], Session]) -> tuple[list[Observation], list[int]]:
    """What to report this round, and the organisations whose link is not watched (any more): off, deactivated, or
    stopped for a reason that is not a refused sign-in."""
    out, unwatched = [], []
    with session_factory() as db:
        rows = db.execute(
            select(Tenant.id, Tenant.name, ReturnCallLink.state, ReturnCallLink.detail,
                   Tenant.is_active & Tenant.return_calls_enabled)
            .join(ReturnCallLink, ReturnCallLink.tenant_id == Tenant.id)).all()
    for tid, name, state, detail, watched in rows:
        key = f"return_calls:{tid}"
        if not watched or (state == STOPPED and detail != SIGN_IN_REFUSED):
            unwatched.append(tid)
            continue
        if state == STOPPED and detail == SIGN_IN_REFUSED:
            out.append(Observation(
                key, tid, False, f"Return calls stopped for {name}: sign-in refused",
                SIGN_IN_REFUSED + ". Check the manager username and password under Settings → Phone system, "
                                  "then press Reconnect."))
        elif state == CONNECTED:
            out.append(Observation(key, tid, True, "", ""))
    return out, unwatched


def _forget(key: str, tenant_id: int, why: str) -> None:
    """Closes the organisation's open incident, if there is one (the engine exists only in the lock holder)."""
    engine = alerts.current()
    if engine is not None and (key, tenant_id) in engine.open_keys("return_calls:"):
        engine.forget(key, tenant_id, why)


def _set_state(session_factory: Callable[[], Session], tid: int, state: str, detail: str | None = None) -> None:
    with session_factory() as db:
        set_state(db, tid, state, detail)


def _password(enc: str) -> str | None:
    try:
        return decrypt_secret(enc)
    except InvalidToken:
        return None


def _store(session_factory: Callable[[], Session], tid: int, event: dict[str, str], when: datetime,
           count: int) -> bool:
    """Stores a missed outbound call and notes the event on the link. True when the record was malformed."""
    malformed = False
    with session_factory() as db:
        tenant = db.get(Tenant, tid)
        if tenant is not None:
            try:
                record = parse_cdr(event, OutboundRules.of(tenant))
            except MalformedCdr:
                record, malformed = None, True
            if record is not None and record.answered:
                # Dealt with: the colleague reached them, so earlier missed calls to the number are no longer pending.
                db.execute(delete(OutboundCall).where(
                    OutboundCall.tenant_id == tid, OutboundCall.number_e164 == record.number_e164,
                    OutboundCall.started_at <= record.started_at))
            elif record is not None:
                db.execute(insert(OutboundCall).values(
                    tenant_id=tid, extension=record.extension, number_e164=record.number_e164,
                    started_at=record.started_at, answered=False, pbx_call_id=record.pbx_call_id,
                    created_at=when).on_conflict_do_nothing(index_elements=["tenant_id", "pbx_call_id"]))
            link = db.get(ReturnCallLink, tid)
            if link is not None:
                link.last_event_at, link.events_24h, link.updated_at = when, count, when
            db.commit()
    return malformed


# ------------------------------------------------------------------ the supervisor

class Supervisor:
    def __init__(self, session_factory: Callable[[], Session], *, reconcile_every: float = RECONCILE_EVERY,
                 backoff: tuple[float, ...] = BACKOFF, ping_every: float = PING_EVERY,
                 allow_loopback: bool = False, report: Callable[[Observation], None] = alerts.report,
                 forget: Callable[[str, int, str], None] | None = None) -> None:
        self.session_factory = session_factory
        self.reconcile_every = reconcile_every
        self.backoff = backoff
        self.ping_every = ping_every
        self.allow_loopback = allow_loopback
        self.report = report
        self.forget = forget or _forget
        # Organisations whose sign-in this process saw refused, with the key that was refused. Set before the stop is
        # written, so a failing write can never lead to another login with the same refused password.
        self._refused: dict[int, Key] = {}
        self.running: dict[int, asyncio.Task] = {}
        self.malformed: dict[int, int] = {}
        self.skipped: dict[int, int] = {}  # events the database refused to store
        self._keys: dict[int, Key] = {}

    async def run(self) -> None:
        while True:
            try:
                await self.reconcile()
            except Exception:  # noqa: BLE001 - one bad round must not end the supervisor
                log.exception("Return-call supervisor round failed")
            await asyncio.sleep(self.reconcile_every)

    async def reconcile(self) -> None:
        # Finished listeners go first, and before the database is read: a listener that stops itself (sign-in
        # refused) has written its stop by the time it is done, so the read below can't want it again.
        for tid, task in list(self.running.items()):
            if task.done():
                del self.running[tid], self._keys[tid]
        wanted = await asyncio.to_thread(_wanted, self.session_factory)
        for tid, refused_key in list(self._refused.items()):
            if wanted.get(tid) != refused_key:  # a new address or password, or no longer wanted at all
                del self._refused[tid]
        for tid in list(self.running):
            if tid not in wanted or self._keys[tid] != wanted[tid]:
                await self._cancel(tid)
        for tid, key in wanted.items():
            if tid not in self.running and self._refused.get(tid) != key:
                self._keys[tid] = key
                self.running[tid] = asyncio.create_task(self._listen(tid, key))
        observations, unwatched = await asyncio.to_thread(_observations, self.session_factory)
        for tid in unwatched:  # an open "sign-in refused" incident of a link nobody runs any more closes
            try:
                await asyncio.to_thread(self.forget, f"return_calls:{tid}", tid, "return calls are off or not running")
            except Exception:  # noqa: BLE001
                log.exception("Couldn't close the return-call incident of organisation %s", tid)
        for observation in observations:
            try:
                await asyncio.to_thread(self.report, observation)
            except Exception:  # noqa: BLE001
                log.exception("Couldn't report the return-call link of organisation %s", observation.tenant_id)

    async def stop(self) -> None:
        for tid in list(self.running):
            await self._cancel(tid)

    async def _cancel(self, tid: int) -> None:
        task = self.running.pop(tid)
        self._keys.pop(tid, None)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001
            log.exception("Return-call listener of organisation %s failed while stopping", tid)

    async def _state(self, tid: int, state: str, detail: str | None = None) -> None:
        await asyncio.to_thread(_set_state, self.session_factory, tid, state, detail)

    async def _write_stop(self, tid: int) -> None:
        """Stores the refusal, trying again until it is stored. Until then `_refused` keeps the key from being
        started; once it is stored the database's stop does that, and the guard is let go (so Reconnect works)."""
        failures = 0
        while True:
            try:
                await self._state(tid, STOPPED, SIGN_IN_REFUSED)
                break
            except Exception:  # noqa: BLE001
                log.exception("Couldn't store the stop of organisation %s's return-call link; trying again", tid)
                await asyncio.sleep(self.backoff[min(failures, len(self.backoff) - 1)])
                failures += 1
        self._refused.pop(tid, None)

    async def _vetted_address(self, host: str, port: int) -> str | None:
        """The address to connect to, or None when it is one a tenant must never make the server connect to."""
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = [info[4][0] for info in infos]
        if not self.allow_loopback and any(_is_blocked_ip(a) for a in addresses):
            return None
        return addresses[0]

    async def _listen(self, tid: int, key: Key) -> None:
        host, port, username, password_enc = key
        failures = 0
        first = True
        times: deque[datetime] = deque()
        while True:
            try:
                address = await self._vetted_address(host, port)
                if address is None:
                    await self._state(tid, STOPPED, NOT_ALLOWED)
                    return
                await self._state(tid, CONNECTING if first else RECONNECTING)
                first = False
                secret = _password(password_enc)
                if secret is None:
                    await self._state(tid, STOPPED, PASSWORD_UNREADABLE)
                    return
                async with AmiEventReader(address, port, username, secret, ping_every=self.ping_every) as reader:
                    up_since = utcnow()
                    await self._state(tid, CONNECTED)
                    try:
                        while True:
                            await self._on_event(tid, await reader.next_event(), times)
                    finally:
                        # Only a link that stayed up earns a fresh backoff: one that drops right after each sign-in
                        # must not log in every few seconds.
                        if utcnow() - up_since >= STABLE_AFTER:
                            failures = 0
            except AmiAuthError:
                self._refused[tid] = key
                await self._write_stop(tid)
                return  # never retried: the server may block this address
            except (OSError, TimeoutError, AmiError):
                pass
            except Exception:  # noqa: BLE001 - a listener that dies silently would leave the link looking connected
                log.exception("Return-call listener of organisation %s failed", tid)
            try:
                await self._state(tid, RECONNECTING)
            except Exception:  # noqa: BLE001
                log.exception("Couldn't record the return-call link state of organisation %s", tid)
            await asyncio.sleep(self.backoff[min(failures, len(self.backoff) - 1)])
            failures += 1

    async def _on_event(self, tid: int, event: dict[str, str], times: deque[datetime]) -> None:
        if (event.get("Event") or "").strip().lower() != "cdr":
            return
        now = utcnow()
        times.append(now)
        while times[0] < now - _DAY:
            times.popleft()
        try:
            malformed = await asyncio.to_thread(_store, self.session_factory, tid, event, now, len(times))
        except Exception:  # noqa: BLE001 - one event the database can't take must not cost the link its connection
            self.skipped[tid] = self.skipped.get(tid, 0) + 1
            log.exception("Skipped a call record for organisation %s that could not be stored (%d so far)", tid,
                          self.skipped[tid])
            return
        if malformed:
            self.malformed[tid] = self.malformed.get(tid, 0) + 1
            log.warning("Skipped an unreadable call record for organisation %s (%d so far)", tid, self.malformed[tid])
