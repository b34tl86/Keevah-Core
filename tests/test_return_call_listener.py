"""The return-call supervisor against a fake AMI server: connections, stored calls, backoff, and the stop that a
refused sign-in leaves. No test connects to a real phone system."""
import asyncio
import contextlib
import socket
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import sessionmaker

from backend import main
from backend.database import Base, get_engine
from backend.models import OutboundCall, ReturnCallLink
from backend.services import return_call_listener
from backend.services.ami_events import SIGN_IN_REFUSED
from backend.services.crypto import encrypt_value
from backend.services.return_call_listener import (
    set_state,
    BACKOFF,
    CONNECTED,
    RECONNECTING,
    STOPPED,
    Supervisor,
    clear_stop,
)
from backend.services.scheduler import Scheduler
from tests.ami_cdr_server import REAL_CDR


@pytest.fixture
def engine(tmp_path):
    """A database file, as in production, not the shared in-memory connection: the supervisor's database work runs
    in threads, and sessions on one shared connection share its transaction, so a read closing in one thread could
    roll back another thread's stop write after it had reported success (and the refused key would be started
    again)."""
    eng = get_engine(f"sqlite:///{tmp_path / 'keevah.db'}")
    # No fsync per commit (half a second per test otherwise); a test needs no crash safety, and isolation is unchanged.
    event.listen(eng, "connect", lambda connection, _record: connection.execute("PRAGMA synchronous=OFF"))
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def recorded():
    return []


@pytest.fixture
def supervisor(factory, recorded):
    return make_supervisor(factory, recorded)


def make_supervisor(factory, recorded, **overrides):
    options = {"reconcile_every": 0.05, "backoff": (0.01, 0.02), "ping_every": 0.05, "allow_loopback": True,
               "report": recorded.append}
    return Supervisor(factory, **{**options, **overrides})


def point_at(db, tenant, port):
    tenant.pbx_host, tenant.pbx_port, tenant.ami_username = "127.0.0.1", port, "ami"
    tenant.ami_password_enc = encrypt_value("s3cret")
    tenant.return_calls_enabled = True
    tenant.outside_line_prefix, tenant.staff_extension_length, tenant.time_zone = "9", 3, "Asia/Dubai"
    db.commit()


async def until(check, db=None, timeout=5.0):
    """Waits for `check()` to hold, reading fresh data each time."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        if db is not None:
            db.expire_all()
        result = check()
        if result:
            return result
        if loop.time() > deadline:
            raise AssertionError("timed out waiting")
        await asyncio.sleep(0.01)


def link_state(db, tenant):
    return lambda: (link := db.get(ReturnCallLink, tenant.id)) is not None and link.state


@contextlib.asynccontextmanager
async def running(supervisor):
    task = asyncio.create_task(supervisor.run())
    try:
        yield supervisor
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await supervisor.stop()


async def rounds(supervisor, count, pause=0.05):
    for _ in range(count):
        await supervisor.reconcile()
        await asyncio.sleep(pause)


async def test_connects_logs_in_once_and_stores_missed_outbound_calls(db, tenant, cdr_ami, supervisor):
    point_at(db, tenant, cdr_ami.port)
    async with running(supervisor):
        await until(lambda: link_state(db, tenant)() == CONNECTED, db)
        cdr_ami.push(REAL_CDR)
        cdr_ami.push(REAL_CDR)
        cdr_ami.push({**REAL_CDR, "UniqueID": "2.0", "Disposition": "ANSWERED", "Destination": "90559999999"})
        await until(lambda: db.get(ReturnCallLink, tenant.id).events_24h == 3, db)
    assert len(cdr_ami.logins) == 1
    assert cdr_ami.logins[0]["Events"] == "cdr"
    rows = db.scalars(select(OutboundCall)).all()
    assert [(r.extension, r.number_e164, r.answered) for r in rows] == [("201", "+971501234140", False)]
    link = db.get(ReturnCallLink, tenant.id)
    assert link.state == "connected" and link.events_24h == 3 and link.last_event_at is not None
    assert any(a.get("Action") == "Logoff" for a in cdr_ami.actions)  # stopping logs off


async def test_refused_sign_in_never_retries_across_rounds_or_restarts(db, tenant, cdr_ami, factory, recorded):
    point_at(db, tenant, cdr_ami.port)
    cdr_ami.refuse = True
    first = make_supervisor(factory, recorded)
    try:
        await rounds(first, 10)
    finally:
        await first.stop()
    second = make_supervisor(factory, recorded)  # a restart of the whole application
    try:
        await rounds(second, 10)
    finally:
        await second.stop()
    assert len(cdr_ami.logins) == 1
    db.expire_all()
    link = db.get(ReturnCallLink, tenant.id)
    assert (link.state, link.detail) == ("stopped", SIGN_IN_REFUSED)
    assert [o.ok for o in recorded if o.key == f"return_calls:{tenant.id}"][:2] == [False, False]
    assert "sign-in refused" in recorded[0].title
    assert "press Reconnect" in recorded[0].detail


async def test_a_credentials_change_clears_the_stop(db, tenant, cdr_ami, supervisor):
    point_at(db, tenant, cdr_ami.port)
    cdr_ami.refuse = True
    await rounds(supervisor, 4)
    assert len(cdr_ami.logins) == 1
    cdr_ami.refuse = False
    clear_stop(db, tenant.id)  # what update_tenant does
    db.commit()
    async with running(supervisor):
        await until(lambda: link_state(db, tenant)() == CONNECTED, db)
    assert len(cdr_ami.logins) == 2


async def test_a_drop_backs_off_and_reconnects(db, tenant, cdr_ami, supervisor, monkeypatch):
    states = []
    real = return_call_listener.set_state
    monkeypatch.setattr(return_call_listener, "set_state",
                        lambda session, tid, state, detail=None: (states.append(state), real(session, tid, state, detail))[1])
    point_at(db, tenant, cdr_ami.port)
    async with running(supervisor):
        await until(lambda: link_state(db, tenant)() == CONNECTED, db)
        cdr_ami.drop()
        await until(lambda: len(cdr_ami.logins) == 2 and link_state(db, tenant)() == CONNECTED, db)
    assert RECONNECTING in states
    assert states.index(RECONNECTING) < len(states) - 1 and states[-1] == CONNECTED


async def test_backoff_follows_5_15_60_300_then_300(db, tenant, factory, recorded, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]  # nothing listens here
    point_at(db, tenant, free_port)
    real_sleep = asyncio.sleep
    delays = []

    async def fake_sleep(delay, *args):
        delays.append(delay)
        await real_sleep(0)

    monkeypatch.setattr(return_call_listener.asyncio, "sleep", fake_sleep)
    sup = make_supervisor(factory, recorded, backoff=BACKOFF)
    key = (tenant.pbx_host, tenant.pbx_port, tenant.ami_username, tenant.ami_password_enc)
    task = asyncio.create_task(sup._listen(tenant.id, key))
    try:
        for _ in range(500):
            if len(delays) >= 6:
                break
            await real_sleep(0.01)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    assert delays[:6] == [5, 15, 60, 300, 300, 300]


async def test_two_missed_pings_mean_dropped_and_reconnect(db, tenant, cdr_ami, factory, recorded, monkeypatch):
    # Each state change is noted as it happens, with the sign-in count and the time, so a slow
    # machine polling the database can't miss the first drop and see the next one instead.
    loop = asyncio.get_running_loop()
    seen = []
    real = return_call_listener.set_state
    monkeypatch.setattr(return_call_listener, "set_state",
                        lambda session, tid, state, detail=None:
                        (seen.append((state, len(cdr_ami.logins), loop.time())), real(session, tid, state, detail))[1])
    point_at(db, tenant, cdr_ami.port)
    cdr_ami.answer_pings = False
    sup = make_supervisor(factory, recorded, backoff=(2.0,))
    async with running(sup):
        await until(lambda: any(state == RECONNECTING for state, _, _ in seen))
        await until(lambda: len(cdr_ami.logins) == 2, timeout=10.0)
        second_sign_in = loop.time()
    states = [state for state, _, _ in seen]
    assert CONNECTED in states and states.index(CONNECTED) < states.index(RECONNECTING)
    _, logins_at_drop, dropped_at = seen[states.index(RECONNECTING)]
    assert logins_at_drop == 1
    assert second_sign_in - dropped_at >= 1.9  # nothing signs in again until the backoff is over


async def test_switching_off_stops_the_listener_and_logs_off(db, tenant, cdr_ami, supervisor):
    point_at(db, tenant, cdr_ami.port)
    async with running(supervisor):
        await until(lambda: link_state(db, tenant)() == CONNECTED, db)
        tenant.return_calls_enabled = False
        db.commit()
        await until(lambda: supervisor.running == {})
        await until(lambda: any(a.get("Action") == "Logoff" for a in cdr_ami.actions))


async def test_a_changed_password_restarts_the_listener(db, tenant, cdr_ami, supervisor):
    point_at(db, tenant, cdr_ami.port)
    async with running(supervisor):
        await until(lambda: link_state(db, tenant)() == CONNECTED, db)
        tenant.ami_password_enc = encrypt_value("other")
        db.commit()
        await until(lambda: len(cdr_ami.logins) == 2, db)
        await until(lambda: link_state(db, tenant)() == STOPPED, db)  # the fake refuses "other": stopped, once
        await rounds(supervisor, 3)
    assert len(cdr_ami.logins) == 2


async def test_a_malformed_event_is_skipped_and_counted(db, tenant, cdr_ami, supervisor):
    point_at(db, tenant, cdr_ami.port)
    async with running(supervisor):
        await until(lambda: link_state(db, tenant)() == CONNECTED, db)
        cdr_ami.push({**REAL_CDR, "UniqueID": ""})
        cdr_ami.push(REAL_CDR)
        await until(lambda: len(db.scalars(select(OutboundCall)).all()) == 1, db)
        assert supervisor.malformed == {tenant.id: 1}


async def test_a_blocked_address_stops_without_connecting_or_alerting(db, tenant, cdr_ami, factory, recorded):
    point_at(db, tenant, cdr_ami.port)  # loopback, and this supervisor doesn't allow it
    sup = make_supervisor(factory, recorded, allow_loopback=False)
    try:
        await rounds(sup, 4)
    finally:
        await sup.stop()
    link = db.get(ReturnCallLink, tenant.id)
    assert (link.state, link.detail) == (STOPPED, return_call_listener.NOT_ALLOWED)
    assert cdr_ami.logins == [] and cdr_ami.actions == []
    assert recorded == []


async def test_inactive_or_unfilled_organisations_are_left_alone(db, tenant, cdr_ami, supervisor):
    point_at(db, tenant, cdr_ami.port)
    tenant.is_active = False
    db.commit()
    await rounds(supervisor, 3)
    assert supervisor.running == {} and cdr_ami.logins == []


@pytest.mark.parametrize("holds_lock", [False, True])
def test_only_the_lock_holder_runs_listeners(engine, tmp_path, monkeypatch, holds_lock):
    from fastapi.testclient import TestClient

    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")

    async def start() -> bool:
        return holds_lock

    ran = []

    async def fake_run(self):
        ran.append(self)
        await asyncio.sleep(3600)

    monkeypatch.setattr(sched, "start", start)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(Supervisor, "run", fake_run)
    with TestClient(main.create_app()):
        pass
    assert len(ran) == (1 if holds_lock else 0)


async def test_a_failed_stop_write_never_lets_the_refused_login_repeat(db, tenant, cdr_ami, factory, recorded, monkeypatch):
    point_at(db, tenant, cdr_ami.port)
    cdr_ami.refuse = True
    real, failures = return_call_listener._set_state, []

    def flaky(session_factory, tid, state, detail=None):
        if state == STOPPED and len(failures) < 3:
            failures.append(state)
            raise RuntimeError("database is locked")
        return real(session_factory, tid, state, detail)

    monkeypatch.setattr(return_call_listener, "_set_state", flaky)
    sup = make_supervisor(factory, recorded)
    try:
        await rounds(sup, 10)
    finally:
        await sup.stop()
    assert len(failures) == 3
    assert len(cdr_ami.logins) == 1  # the stop is kept trying until it is written, and nothing logs in meanwhile
    db.expire_all()
    assert db.get(ReturnCallLink, tenant.id).state == STOPPED


async def test_a_refused_key_is_not_started_again_even_when_the_stop_is_not_stored(db, tenant, cdr_ami, factory, recorded):
    point_at(db, tenant, cdr_ami.port)
    sup = make_supervisor(factory, recorded)
    key = (tenant.pbx_host, tenant.pbx_port, tenant.ami_username, tenant.ami_password_enc)
    sup._refused[tenant.id] = key  # a refusal this process saw whose stop never reached the database
    try:
        await rounds(sup, 3)
        assert sup.running == {} and cdr_ami.logins == []
        tenant.ami_password_enc = encrypt_value("s3cret")  # a new password is a new key: tried once
        db.commit()
        await rounds(sup, 3)
    finally:
        await sup.stop()
    assert len(cdr_ami.logins) == 1 and tenant.id not in sup._refused


@pytest.mark.parametrize("how", ["switched off", "deactivated", "not allowed", "password unreadable"])
async def test_a_refused_sign_in_incident_closes_when_the_link_is_not_watched_any_more(
        db, tenant, factory, recorded, how, monkeypatch):
    from backend.services import alerts
    from backend.services.alerts.engine import AlertEngine, Observation

    point_at(db, tenant, 59999)
    engine = AlertEngine(factory, notify=lambda *_a, **_k: [], tz=None)
    monkeypatch.setattr(alerts, "_engine", engine)
    set_state(db, tenant.id, STOPPED, SIGN_IN_REFUSED)
    key = f"return_calls:{tenant.id}"
    for _ in range(2):
        engine.observe([Observation(key, tenant.id, False, "Return calls stopped", SIGN_IN_REFUSED)])
    assert engine.open_keys("return_calls:") == {(key, tenant.id)}

    if how == "switched off":
        tenant.return_calls_enabled = False
    elif how == "deactivated":
        tenant.is_active = False
    elif how == "not allowed":
        set_state(db, tenant.id, STOPPED, return_call_listener.NOT_ALLOWED)
    else:
        set_state(db, tenant.id, STOPPED, return_call_listener.PASSWORD_UNREADABLE)
    db.commit()
    sup = make_supervisor(factory, [], report=alerts.report)
    await sup.reconcile()
    assert engine.open_keys("return_calls:") == set()


async def test_an_answered_outbound_call_clears_that_organisations_missed_rows_for_the_number(
        db, tenant, cdr_ami, supervisor):
    from tests.conftest import make_tenant
    other = make_tenant(db, "Other Ltd", "other")
    point_at(db, tenant, cdr_ami.port)
    for t, call_id in ((tenant, "keep-other-number"), (other, "keep-other-org")):
        db.add(OutboundCall(tenant_id=t.id, extension="201", number_e164="+971501234140" if t is other else "+971551112222",
                            started_at=datetime(2026, 12, 4, 8), answered=False, pbx_call_id=call_id))
    db.commit()
    async with running(supervisor):
        await until(lambda: link_state(db, tenant)() == CONNECTED, db)
        cdr_ami.push(REAL_CDR)  # missed, 13:34 UTC
        cdr_ami.push({**REAL_CDR, "UniqueID": "2.0", "StartTime": "2026-12-04 18:00:00", "Disposition": "ANSWERED"})
        await until(lambda: db.get(ReturnCallLink, tenant.id).events_24h == 2, db)
        cdr_ami.push({**REAL_CDR, "UniqueID": "3.0", "StartTime": "2026-12-04 19:00:00"})  # missed again, later
        await until(lambda: db.get(ReturnCallLink, tenant.id).events_24h == 3, db)
    ids = sorted(r.pbx_call_id for r in db.scalars(select(OutboundCall)))
    assert ids == ["3.0", "keep-other-number", "keep-other-org"]


async def test_a_database_error_storing_one_event_skips_it_and_keeps_the_connection(
        db, tenant, cdr_ami, supervisor, monkeypatch):
    real, calls = return_call_listener._store, []

    def flaky(*args):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database is locked")
        return real(*args)

    monkeypatch.setattr(return_call_listener, "_store", flaky)
    point_at(db, tenant, cdr_ami.port)
    async with running(supervisor):
        await until(lambda: link_state(db, tenant)() == CONNECTED, db)
        cdr_ami.push(REAL_CDR)
        cdr_ami.push({**REAL_CDR, "UniqueID": "2.0"})
        await until(lambda: len(db.scalars(select(OutboundCall)).all()) == 1, db)
        assert supervisor.skipped == {tenant.id: 1}
    assert len(cdr_ami.logins) == 1


async def flapping(db, tenant, cdr_ami, factory, recorded, monkeypatch, *, up_for, rounds_):
    """Runs one listener against the fake server, closing each connection after `up_for` of fake time; returns the
    backoff sleeps it asked for."""
    point_at(db, tenant, cdr_ami.port)
    real_sleep = asyncio.sleep
    delays = []

    async def fake_sleep(delay, *args):
        delays.append(delay)
        await real_sleep(0.02)

    monkeypatch.setattr(return_call_listener.asyncio, "sleep", fake_sleep)
    clock = [datetime(2026, 12, 4, 10, 0)]
    monkeypatch.setattr(return_call_listener, "utcnow", lambda: clock[0])
    sup = make_supervisor(factory, recorded, backoff=BACKOFF, ping_every=3600)
    key = (tenant.pbx_host, tenant.pbx_port, tenant.ami_username, tenant.ami_password_enc)
    task = asyncio.create_task(sup._listen(tenant.id, key))
    try:
        for i in range(rounds_):
            await until(lambda: len(cdr_ami.logins) == i + 1 and link_state(db, tenant)() == CONNECTED, db)
            clock[0] += up_for
            cdr_ami.drop()
        await until(lambda: len([d for d in delays if d in BACKOFF]) >= rounds_)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    assert len(cdr_ami.logins) <= rounds_ + 1
    return [d for d in delays if d in BACKOFF]


async def test_a_link_that_drops_right_after_each_login_still_waits_the_full_backoff(
        db, tenant, cdr_ami, factory, recorded, monkeypatch):
    delays = await flapping(db, tenant, cdr_ami, factory, recorded, monkeypatch,
                            up_for=timedelta(seconds=1), rounds_=4)
    assert delays[:4] == [5, 15, 60, 300]


async def test_a_link_that_stayed_up_long_enough_starts_the_backoff_again(
        db, tenant, cdr_ami, factory, recorded, monkeypatch):
    delays = await flapping(db, tenant, cdr_ami, factory, recorded, monkeypatch,
                            up_for=timedelta(minutes=6), rounds_=3)
    assert delays[:3] == [5, 5, 5]
