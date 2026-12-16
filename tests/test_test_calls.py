"""The test call: Keevah rings a number or extension through the organisation's own phone line, so the admin hears
exactly what a caller hears, and the test proves the route reaches the right organisation."""
import hashlib
import logging
import secrets
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.config import settings
from backend.database import utcnow
from backend.models import AuditEvent, CallLog, CallTally, KnowledgeQuestion, Tenant
from backend.services import system_status, test_calls
from backend.services.ami_service import AmiError
from backend.services.email_service import send_call_summary_job
from backend.services.scope import resolve_scope
from tests.conftest import make_call_log, make_tenant
from tests.test_alerts import CustomerPbx
from tests.test_ami_service import ListingAmi

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}
UUID = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"
OTHER_UUID = "5a4d3b2f-9c8e-4d7f-8a1b-2c3d4e5f6a70"
OUT_FIELDS = {"id", "status", "detail", "target", "created_at", "updated_at", "call_log_id"}
TestCall = test_calls.TestCall
run = test_calls.run  # the real one, also where the `scheduled` fixture records instead


def wire(db, tenant, trunk="acme-pbx", route="from-acme"):
    tenant.asterisk_trunk, tenant.asterisk_context = trunk, route
    db.commit()
    return tenant


@pytest.fixture
def wired(db, tenant):
    return wire(db, tenant)


@pytest.fixture
def scheduled(monkeypatch):
    """The background run, recorded instead of ringing anyone."""
    calls = []

    async def fake_run(test_id, engine):
        calls.append((test_id, engine))

    monkeypatch.setattr(test_calls, "run", fake_run)
    return calls


@pytest.fixture
async def local_manager(monkeypatch):
    """Keevah's own Asterisk manager (fake): acme-pbx sends its calls to from-acme, globex-pbx to from-globex, and no
    other trunk exists. Originate answers Success unless a test sets an error for it."""
    server = ListingAmi({})
    server.endpoints = {"acme-pbx": "from-acme", "globex-pbx": "from-globex"}

    def endpoint(msg):
        trunk = msg.get("Endpoint")
        if trunk not in server.endpoints:
            return f"Unable to retrieve endpoint {trunk}"
        return [{"Event": "EndpointDetail", "ObjectName": trunk, "Context": server.endpoints[trunk]},
                {"Event": "AuthDetail", "ObjectName": trunk, "Username": "acme", "Password": "fake-auth-pw"},
                {"Event": "ContactStatusDetail", "AOR": trunk, "Status": "Reachable"}]

    server.lists["PJSIPShowEndpoint"] = endpoint
    await server.start()
    monkeypatch.setattr(settings, "asterisk_ami_host", "127.0.0.1")
    monkeypatch.setattr(settings, "asterisk_ami_port", server.port)
    monkeypatch.setattr(settings, "asterisk_ami_username", "keevah")
    monkeypatch.setattr(settings, "asterisk_ami_secret", "local-secret")
    yield server
    await server.stop()


def sent(manager, action):
    return [a for a in manager.actions if a["Action"] == action]


def stored(db, test) -> TestCall:
    db.expire_all()
    return db.get(TestCall, test.id)


def ringing(db, tenant, user, target="201"):
    """A test whose phone is ringing, and the token its call carries."""
    test = test_calls.start(db, resolve_scope(db, user, tenant.id), target)
    token = secrets.token_urlsafe(32)
    test.status, test.token_hash = "ringing", test_calls.token_digest(token)
    db.commit()
    return test, token


def events(db, action):
    db.expire_all()
    return db.query(AuditEvent).filter_by(action=action).order_by(AuditEvent.id).all()


# ------------------------------------------------------------------ wiring


def test_wiring_fields_super_admin_only_and_unique(super_admin_client, admin_client, db, tenant):
    url = f"/api/tenants/{tenant.id}"
    assert admin_client.put(url, json={"asterisk_trunk": "acme-pbx"}, headers=H).status_code == 403
    assert admin_client.put(url, json={"asterisk_context": "from-acme"}, headers=H).status_code == 403

    resp = super_admin_client.put(url, json={"asterisk_trunk": "acme-pbx", "asterisk_context": "from-acme"}, headers=H)
    assert resp.status_code == 200
    assert (resp.json()["asterisk_trunk"], resp.json()["asterisk_context"]) == ("acme-pbx", "from-acme")
    assert admin_client.get(url).json()["asterisk_trunk"] == "acme-pbx"  # admins may read it
    (event,) = events(db, "tenant.wiring_changed")
    assert event.details == {"changes": {"asterisk_trunk": [None, "acme-pbx"], "asterisk_context": [None, "from-acme"]}}
    assert event.tenant_id == tenant.id
    assert events(db, "tenant.updated") == []  # audited on its own
    super_admin_client.put(url, json={"asterisk_trunk": "acme-pbx"}, headers=H)  # no change: nothing audited
    assert len(events(db, "tenant.wiring_changed")) == 1

    for bad in ("acme pbx", "acme;Hangup", "acme,x=1", "a" * 65, "acme-pbx\n", "ácme"):
        assert super_admin_client.put(url, json={"asterisk_trunk": bad}, headers=H).status_code == 422, bad
        assert super_admin_client.put(url, json={"asterisk_context": bad}, headers=H).status_code == 422, bad

    other = make_tenant(db, "Globex", "globex")
    other_url = f"/api/tenants/{other.id}"
    resp = super_admin_client.put(other_url, json={"asterisk_trunk": "acme-pbx"}, headers=H)
    assert resp.status_code == 409 and resp.json()["detail"] == "Another organisation already uses this trunk."
    resp = super_admin_client.put(other_url, json={"asterisk_context": "from-acme"}, headers=H)
    assert resp.status_code == 409 and resp.json()["detail"] == "Another organisation already uses this route."
    db.expire_all()
    assert db.get(Tenant, other.id).asterisk_trunk is None

    # Cleared (blank or null), the names are free for another organisation.
    resp = super_admin_client.put(url, json={"asterisk_trunk": "", "asterisk_context": None}, headers=H)
    assert resp.status_code == 200 and resp.json()["asterisk_trunk"] is None and resp.json()["asterisk_context"] is None
    assert super_admin_client.put(other_url, json={"asterisk_trunk": "acme-pbx"}, headers=H).status_code == 200

    # Two saves at the same moment both pass the check; the database refuses the second, with the same message.
    from backend.routers import tenants as tenants_router

    real_clash, checks = tenants_router._wiring_clash, []

    def raced(*args):
        checks.append(args)
        return None if len(checks) == 1 else real_clash(*args)

    tenants_router._wiring_clash = raced
    try:
        resp = super_admin_client.put(url, json={"asterisk_trunk": "acme-pbx"}, headers=H)
    finally:
        tenants_router._wiring_clash = real_clash
    assert resp.status_code == 409 and resp.json()["detail"] == "Another organisation already uses this trunk."
    db.expire_all()
    db.get(Tenant, tenant.id).asterisk_trunk = "acme-pbx"
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_wiring_columns_reach_existing_databases(tmp_path):
    from sqlalchemy import create_engine, text

    from backend.database import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(text("INSERT INTO tenants (id, name) VALUES (1, 'Old Co'), (2, 'Other Co')"))
    run_migrations(eng)
    run_migrations(eng)  # twice is harmless
    with eng.begin() as conn:
        wiring = conn.execute(text("SELECT asterisk_trunk, asterisk_context FROM tenants WHERE id = 1")).one()
        assert tuple(wiring) == (None, None)
        conn.execute(text("UPDATE tenants SET asterisk_trunk = 'old-pbx', asterisk_context = 'from-old' WHERE id = 1"))
    for column, value in (("asterisk_trunk", "old-pbx"), ("asterisk_context", "from-old")):
        with pytest.raises(IntegrityError), eng.begin() as conn:
            conn.execute(text(f"UPDATE tenants SET {column} = '{value}' WHERE id = 2"))


# ------------------------------------------------------------------ the check before dialling, and the dial


async def test_test_call_refused_when_trunk_context_differs(db, engine, wired, admin, local_manager):
    local_manager.endpoints["acme-pbx"] = "from-globex"  # the trunk's calls go to another organisation's route
    test = test_calls.start(db, resolve_scope(db, admin, wired.id), "201")
    await test_calls.run(test.id, engine)
    after = stored(db, test)
    assert after.status == "failed"
    assert after.detail == "The phone system sends this trunk's calls to from-globex, not from-acme."
    assert sent(local_manager, "PJSIPShowEndpoint")[0]["Endpoint"] == "acme-pbx"
    assert sent(local_manager, "Originate") == []  # nobody at another company is rung


async def test_test_call_refused_for_unknown_trunk(db, engine, tenant, admin, local_manager):
    wire(db, tenant, "hooli-pbx", "from-hooli")
    test = test_calls.start(db, resolve_scope(db, admin, tenant.id), "201")
    await test_calls.run(test.id, engine)
    after = stored(db, test)
    assert (after.status, after.detail) == ("failed", "Asterisk has no trunk called hooli-pbx.")
    assert sent(local_manager, "Originate") == []


async def test_test_call_originate_fields(db, engine, app, wired, admin, local_manager, caplog):
    from fastapi.testclient import TestClient

    from tests.conftest import authenticate

    caplog.set_level(logging.DEBUG)
    customer = CustomerPbx()  # the organisation's own PBX: the test call never logs in to it
    wired.pbx_host, wired.pbx_port, wired.ring_seconds = "127.0.0.1", await customer.start(), 30
    db.commit()
    try:
        test = test_calls.start(db, resolve_scope(db, admin, wired.id), "+971501234567")
        assert test.status == "checking" and test.token_hash is None
        await test_calls.run(test.id, engine)
    finally:
        await customer.stop()

    (originate,) = sent(local_manager, "Originate")
    assert {k: v for k, v in originate.items() if k not in ("ActionID", "Variable")} == {
        "Action": "Originate", "Channel": "PJSIP/+971501234567@acme-pbx", "Context": "from-acme", "Exten": "0",
        "Priority": "1", "Timeout": "30000", "CallerID": '"Keevah test call"'}
    name, _, token = originate["Variable"].partition("=")
    assert name == "KEEVAH_TEST" and len(token) >= 40 and token.replace("-", "").replace("_", "").isalnum()
    names = [a["Action"] for a in local_manager.actions]
    assert names.index("PJSIPShowEndpoint") < names.index("Originate")  # checked before dialling
    assert {a["Username"] for a in sent(local_manager, "Login")} == {"keevah"}  # Keevah's own manager only
    assert customer.connections == 0

    after = stored(db, test)
    assert after.status == "answered" and after.token_hash == hashlib.sha256(token.encode()).hexdigest()
    # The token goes to Asterisk only: never logged, audited or returned, and the trunk's auth secret isn't logged.
    assert token not in caplog.text and "fake-auth-pw" not in caplog.text
    assert all(token not in str(e.details) for e in db.query(AuditEvent).all())
    (requested,) = events(db, "test_call.requested")
    assert requested.details == {"target": "+971501234567"} and requested.tenant_id == wired.id
    admin_client = authenticate(TestClient(app), admin)
    resp = admin_client.get(f"/api/tenants/{wired.id}/test-calls/{test.id}")
    assert resp.status_code == 200 and set(resp.json()) == OUT_FIELDS and resp.json()["status"] == "answered"
    listed = admin_client.get(f"/api/tenants/{wired.id}/test-calls")
    assert token not in resp.text + listed.text and after.token_hash not in resp.text + listed.text


async def test_a_claim_before_asterisk_says_answered_is_kept(db, engine, wired, admin, local_manager):
    # The answered call runs the dialplan, and the telephony service claims it, while Asterisk's reply to the
    # Originate is still on its way: the later "answered" mustn't undo "talking".
    def answered_and_claimed(msg):
        token = msg["Variable"].partition("=")[2]
        assert test_calls.claim(db, token, wired.id, UUID).ok is True
        # (no events to list: Asterisk then replies Success)

    local_manager.lists["Originate"] = answered_and_claimed
    test = test_calls.start(db, resolve_scope(db, admin, wired.id), "201")
    await run(test.id, engine)
    after = stored(db, test)
    assert (after.status, after.call_uuid) == ("talking", UUID)


async def test_switched_off_organisation_cant_test(super_admin_client, db, engine, wired, admin, scheduled,
                                                  local_manager):
    wired.is_active = False
    db.commit()
    resp = super_admin_client.post(f"/api/tenants/{wired.id}/test-calls", json={"target": "201"}, headers=H)
    assert resp.status_code == 422 and resp.json()["detail"] == "This organisation is switched off."
    assert scheduled == [] and db.query(TestCall).count() == 0

    # Switched off between the request and the dial: no call is placed.
    wired.is_active = True
    db.commit()
    test = test_calls.start(db, resolve_scope(db, admin, wired.id), "201")
    wired.is_active = False
    db.commit()
    await run(test.id, engine)
    assert (stored(db, test).status, stored(db, test).detail) == ("failed", "This organisation is switched off.")
    assert local_manager.actions == []


class ScriptedManager:
    """Keevah's manager as a script: what PJSIPShowEndpoint and Originate do (a reply, or an exception to raise)."""

    def __init__(self, endpoint=None, originate=None):
        self.endpoint = endpoint if endpoint is not None else [{"Event": "EndpointDetail", "Context": "from-acme"}]
        self.originate = originate
        self.actions: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return None

    async def action_list(self, name, **_fields):
        self.actions.append(name)
        if isinstance(self.endpoint, BaseException):
            raise self.endpoint
        return self.endpoint

    async def action(self, name, *, _timeout=None, **_fields):
        self.actions.append(name)
        if isinstance(self.originate, BaseException):
            raise self.originate
        return {"Response": "Success"}


@pytest.mark.parametrize(("problem", "detail"), [
    (AmiError("AMI connection closed"), "Lost the connection to Keevah's Asterisk before the phone rang."),
    (TimeoutError(), "Keevah's Asterisk didn't answer in time, so no call was placed."),
], ids=["dropped", "timed-out"])
async def test_pre_dial_check_dropped_or_timed_out_places_no_call(db, engine, wired, admin, problem, detail):
    manager = ScriptedManager(endpoint=problem)
    test = test_calls.start(db, resolve_scope(db, admin, wired.id), "201")
    await run(test.id, engine, ami_factory=lambda: manager)
    assert (stored(db, test).status, stored(db, test).detail) == ("failed", detail)
    assert manager.actions == ["PJSIPShowEndpoint"]  # never dialled


@pytest.mark.parametrize(("endpoint", "originate", "detail"), [
    (AmiError("Permission denied"), None,
     "Keevah's Asterisk wouldn't show the trunk's settings: its manager user needs write = call,originate,system."),
    (ConnectionResetError(), None, "Lost the connection to Keevah's Asterisk before the phone rang."),
    (None, AmiError("Permission denied"), "Keevah's Asterisk refused to place the call."),
    (None, AmiError("AMI connection closed"), "Lost the connection to Keevah's Asterisk while the phone was ringing."),
    (None, ConnectionResetError(), "Lost the connection to Keevah's Asterisk while the phone was ringing."),
    (None, TimeoutError(), "Keevah's Asterisk didn't say how the call went."),
    (None, RuntimeError("a bug"), "Something went wrong placing the call. Try again."),
], ids=["check-refused", "check-reset", "originate-refused", "originate-closed", "originate-reset",
        "originate-no-reply", "unexpected"])
async def test_every_failure_ends_the_test_with_a_plain_reason(db, engine, wired, admin, endpoint, originate, detail):
    manager = ScriptedManager(endpoint=endpoint, originate=originate)
    test = test_calls.start(db, resolve_scope(db, admin, wired.id), "201")
    await run(test.id, engine, ami_factory=lambda: manager)
    after = stored(db, test)
    assert (after.status, after.detail) == ("failed", detail)
    assert test_calls.start(db, resolve_scope(db, admin, wired.id), "202").status == "checking"  # the slot is free


async def test_test_call_rejects_unsafe_target(admin_client, super_admin_client, db, engine, wired, admin, scheduled,
                                               local_manager):
    url = f"/api/tenants/{wired.id}/test-calls"
    for target in ("123;Hangup", "1", "1" * 21, "+", "12 34", "+12\n", "١٢٣", "201@evil", "201,x=1", "", 201):
        for client in (admin_client, super_admin_client):
            resp = client.post(url, json={"target": target}, headers=H)
            assert resp.status_code == 422, target
    assert db.scalars(select(TestCall)).all() == [] and scheduled == []
    assert super_admin_client.post(url, json={"target": "+" + "9" * 20}, headers=H).status_code == 202

    # Checked again before anything reaches an AMI header: a row that got past start() is still refused.
    db.query(TestCall).delete()
    db.commit()
    for target, trunk, route in (("123;Hangup", "acme-pbx", "from-acme"), ("201", "acme-pbx\r\nAction: Originate",
                                                                            "from-acme")):
        db.query(TestCall).delete()
        wired.asterisk_trunk, wired.asterisk_context = trunk, route
        db.add(row := TestCall(tenant_id=wired.id, target=target, status="checking"))
        db.commit()
        await run(row.id, engine)
        assert stored(db, row).status == "failed"
        assert stored(db, row).detail == "The number or the phone wiring isn't in a form Keevah can dial."
    assert local_manager.actions == []


# ------------------------------------------------------------------ who may ring what


LOCAL = ["12", "201", "123456", "04234567", "042345678", "0501234567", "+97142345678", "+971501234567",
         "0097142345678", "00971501234567"]
NOT_LOCAL = ["1234567", "+201", "+441234567890", "00441234567890", "0012025550123", "0900123456", "09001234",
             "+971900123456", "00971900123456", "+9710501234567", "0501234567890", "+97150123"]
OPERATOR_ONLY = "Ask the platform operator to ring this number."


@pytest.mark.parametrize("target", LOCAL)
def test_admin_may_ring_extensions_and_local_numbers(target):
    assert test_calls.local_target(target) is True


@pytest.mark.parametrize("target", NOT_LOCAL)
def test_international_and_premium_numbers_are_not_local(target):
    assert test_calls.local_target(target) is False


def test_admin_test_calls_only_local_numbers(admin_client, super_admin_client, db, wired, scheduled):
    url = f"/api/tenants/{wired.id}/test-calls"
    for target in ("+441234567890", "0900123456", "+971900123456"):  # international, premium, premium from abroad
        resp = admin_client.post(url, json={"target": target}, headers=H)
        assert resp.status_code == 403 and resp.json()["detail"] == OPERATOR_ONLY, target
    assert db.scalars(select(TestCall)).all() == [] and scheduled == []
    assert events(db, "test_call.requested") == []

    def finish_last():
        db.query(TestCall).update({"status": "finished"})
        db.commit()

    assert admin_client.post(url, json={"target": "0501234567"}, headers=H).status_code == 202
    finish_last()
    # A super admin may ring anything that is a number.
    for target in ("+441234567890", "0900123456"):
        assert super_admin_client.post(url, json={"target": target}, headers=H).status_code == 202, target
        finish_last()
    assert [e.details["target"] for e in events(db, "test_call.requested")] == [
        "0501234567", "+441234567890", "0900123456"]


EMERGENCY = ["112", "911", "999", "998", "997", "996", "000", "+112", "00112", "+911", "+000", "00000", "+971999",
             "00971999", "+971112", "+971000",
             # however many prefixes, and a trunk 0 after the country code
             "+00999", "+00971999", "0000971999", "+00112", "+9710999", "009710999", "+0000971000", "0999", "971999",
             # a trunk 0 in front of an emergency number written with zeros
             "0000", "00000000", "+0000", "000000", "9710000", "0971000"]
NO_EMERGENCY = "Test calls can't ring emergency numbers."


def test_test_calls_never_ring_emergency_numbers(admin_client, super_admin_client, db, wired, scheduled):
    url = f"/api/tenants/{wired.id}/test-calls"
    for target in EMERGENCY:
        for client in (admin_client, super_admin_client):  # nobody may, super admins included
            resp = client.post(url, json={"target": target}, headers=H)
            assert resp.status_code == 422 and resp.json()["detail"] == NO_EMERGENCY, target
    assert db.scalars(select(TestCall)).all() == [] and scheduled == []
    assert events(db, "test_call.requested") == []
    # A number that only contains one is a number like any other.
    for target in ("+9719990000", "0501120000", "+441129990000"):
        assert test_calls.emergency_number(target) is False, target
    assert super_admin_client.post(url, json={"target": "+9719990000"}, headers=H).status_code == 202


@pytest.mark.parametrize("target", ["999", "+00999", "+9710999", "0000971112"])
async def test_an_emergency_number_stored_anyway_is_never_dialled(db, engine, wired, local_manager, target):
    db.add(row := TestCall(tenant_id=wired.id, target=target, status="checking"))
    db.commit()
    await run(row.id, engine)
    assert (stored(db, row).status, stored(db, row).detail) == ("failed", NO_EMERGENCY)
    assert local_manager.actions == []


# ------------------------------------------------------------------ limits and scope


def test_one_test_call_per_org(admin_client, super_admin_client, db, engine, wired, scheduled, monkeypatch):
    url = f"/api/tenants/{wired.id}/test-calls"
    first = admin_client.post(url, json={"target": "201"}, headers=H)
    assert first.status_code == 202
    body = first.json()
    assert set(body) == OUT_FIELDS and (body["status"], body["target"], body["call_log_id"]) == ("checking", "201", None)
    assert [test_id for test_id, _ in scheduled] == [body["id"]]
    assert scheduled[0][1] is engine  # it runs against the request's database

    second = admin_client.post(url, json={"target": "202"}, headers=H)
    assert second.status_code == 409 and second.json()["detail"] == "A test call is already in progress."

    # Another organisation tests at the same time.
    other = wire(db, make_tenant(db, "Globex", "globex"), "globex-pbx", "from-globex")
    assert super_admin_client.post(f"/api/tenants/{other.id}/test-calls", json={"target": "201"},
                                   headers=H).status_code == 202

    # Two requests at the same moment both see no test running; the database lets only one through.
    monkeypatch.setattr(test_calls, "_active", lambda *_a: None)
    racing = admin_client.post(url, json={"target": "203"}, headers=H)
    assert racing.status_code == 409 and racing.json()["detail"] == "A test call is already in progress."
    db.expire_all()
    assert db.query(TestCall).filter_by(tenant_id=wired.id).count() == 1
    assert [e.details for e in events(db, "test_call.requested") if e.tenant_id == wired.id] == [{"target": "201"}]


def test_five_per_hour(admin_client, db, wired, scheduled, monkeypatch):
    now = utcnow()
    for minutes in (70, 50, 40, 30, 20):  # four in the last hour; the first is older
        db.add(TestCall(tenant_id=wired.id, target="201", status="finished", created_at=now - timedelta(minutes=minutes),
                        updated_at=now - timedelta(minutes=minutes)))
    db.commit()
    url = f"/api/tenants/{wired.id}/test-calls"
    fifth = admin_client.post(url, json={"target": "201"}, headers=H)
    assert fifth.status_code == 202
    db.get(TestCall, fifth.json()["id"]).status = "no_answer"
    db.commit()

    sixth = admin_client.post(url, json={"target": "201"}, headers=H)
    assert sixth.status_code == 429 and sixth.json()["detail"] == "Up to 5 test calls an hour."

    # A request that counted before another's test was saved is still refused once its own is in.
    real, counted = test_calls._requested_since, []

    def saw_room_first(*args):
        counted.append(args)
        return 0 if len(counted) == 1 else real(*args)

    monkeypatch.setattr(test_calls, "_requested_since", saw_room_first)
    raced = admin_client.post(url, json={"target": "201"}, headers=H)
    assert raced.status_code == 429 and raced.json()["detail"] == "Up to 5 test calls an hour."
    assert len(counted) == 2
    db.expire_all()
    assert db.query(TestCall).filter_by(tenant_id=wired.id).count() == 6
    assert len(scheduled) == 1 and len(events(db, "test_call.requested")) == 1


def test_test_call_other_org_404(admin_client, viewer_client, super_admin_client, db, wired, scheduled):
    other = wire(db, make_tenant(db, "Globex", "globex"), "globex-pbx", "from-globex")
    theirs = super_admin_client.post(f"/api/tenants/{other.id}/test-calls", json={"target": "201"}, headers=H).json()
    mine = admin_client.post(f"/api/tenants/{wired.id}/test-calls", json={"target": "202"}, headers=H).json()

    assert admin_client.post(f"/api/tenants/{other.id}/test-calls", json={"target": "201"}, headers=H).status_code == 404
    assert admin_client.get(f"/api/tenants/{other.id}/test-calls").status_code == 404
    assert admin_client.get(f"/api/tenants/{other.id}/test-calls/{theirs['id']}").status_code == 404
    assert admin_client.get(f"/api/tenants/{wired.id}/test-calls/{theirs['id']}").status_code == 404
    assert admin_client.get(f"/api/tenants/{wired.id}/test-calls/999").status_code == 404
    assert [t["id"] for t in admin_client.get(f"/api/tenants/{wired.id}/test-calls").json()] == [mine["id"]]

    assert viewer_client.post(f"/api/tenants/{wired.id}/test-calls", json={"target": "201"}, headers=H).status_code == 403
    assert viewer_client.get(f"/api/tenants/{wired.id}/test-calls").status_code == 403
    assert viewer_client.get(f"/api/tenants/{wired.id}/test-calls/{mine['id']}").status_code == 403

    assert super_admin_client.get(f"/api/tenants/{other.id}/test-calls/{theirs['id']}").json()["target"] == "201"
    assert super_admin_client.post("/api/tenants/999/test-calls", json={"target": "201"}, headers=H).status_code == 404

    unwired = make_tenant(db, "Initech", "initech")
    resp = super_admin_client.post(f"/api/tenants/{unwired.id}/test-calls", json={"target": "201"}, headers=H)
    assert resp.status_code == 422
    assert resp.json()["detail"] == "Ask the operator to enter this organisation's phone wiring first."


def test_list_newest_first_and_limited(admin_client, db, wired):
    now = utcnow()
    for minutes in range(8, 0, -1):
        db.add(TestCall(tenant_id=wired.id, target=f"20{minutes}", status="finished",
                        created_at=now - timedelta(hours=minutes), updated_at=now - timedelta(hours=minutes)))
    db.commit()
    url = f"/api/tenants/{wired.id}/test-calls"
    assert [t["target"] for t in admin_client.get(url).json()] == ["201", "202", "203", "204", "205"]
    assert len(admin_client.get(url, params={"limit": 2}).json()) == 2
    assert admin_client.get(url, params={"limit": 0}).status_code == 422


# ------------------------------------------------------------------ Review Focus 3: nobody answers, nobody claims


async def test_unanswered_test_call_frees_slot(db, engine, wired, admin, local_manager, monkeypatch):
    local_manager.errors["Originate"] = "Originate failed"  # what Asterisk's synchronous Originate says
    test = test_calls.start(db, resolve_scope(db, admin, wired.id), "201")
    ticks = iter([100.0, 125.0])  # it rang for the organisation's 25 seconds
    await test_calls.run(test.id, engine, clock=lambda: next(ticks))
    after = stored(db, test)
    assert (after.status, after.detail) == ("no_answer", "Nobody answered within 25 seconds.")

    # The slot is free: a turned-down call (busy, declined, unreachable) fails at once, and frees it too.
    again = test_calls.start(db, resolve_scope(db, admin, wired.id), "202")
    ticks = iter([100.0, 101.5])
    await test_calls.run(again.id, engine, clock=lambda: next(ticks))
    after = stored(db, again)
    assert after.status == "failed"
    assert after.detail == "The call didn't go through: the line was busy, turned it down or couldn't be reached."

    # Keevah's Asterisk can't be reached: the test ends at once rather than staying "Checking".
    third = test_calls.start(db, resolve_scope(db, admin, wired.id), "203")
    monkeypatch.setattr(settings, "asterisk_ami_port", 1)
    await test_calls.run(third.id, engine)
    assert (stored(db, third).status, stored(db, third).detail) == ("failed", "Couldn't reach Keevah's Asterisk.")

    # Nor is it set up.
    fourth = test_calls.start(db, resolve_scope(db, admin, wired.id), "204")
    monkeypatch.setattr(settings, "asterisk_ami_username", "")
    await test_calls.run(fourth.id, engine)
    assert stored(db, fourth).status == "failed"
    assert stored(db, fourth).detail == "Keevah's Asterisk manager isn't set up, so it can't place calls."
    assert test_calls.start(db, resolve_scope(db, admin, wired.id), "205").status == "checking"  # free again


async def test_manager_login_refused_says_so(db, engine, wired, admin, local_manager):
    local_manager.errors["Login"] = "Authentication failed"
    test = test_calls.start(db, resolve_scope(db, admin, wired.id), "201")
    await run(test.id, engine)
    assert (stored(db, test).status, stored(db, test).detail) == (
        "failed", "Keevah's Asterisk refused its manager user name or secret (ASTERISK_AMI_*).")
    assert sent(local_manager, "PJSIPShowEndpoint") == []


def test_stuck_test_call_closed_after_10_minutes(db, engine, super_admin):
    now = utcnow()
    tests = {}
    for i, status in enumerate(("checking", "ringing", "answered", "talking", "recent")):
        tenant = wire(db, make_tenant(db, f"Org {i}", f"org{i}"), f"org{i}-pbx", f"from-org{i}")
        age = timedelta(minutes=9 if status == "recent" else 11)
        tests[status] = TestCall(tenant_id=tenant.id, target="201", status="ringing" if status == "recent" else status,
                                 created_at=now - age, updated_at=now - age)
        db.add(tests[status])
    db.commit()

    assert test_calls.close_stuck(sessionmaker(bind=engine), now=lambda: now) == 4
    db.expire_all()
    for status in ("checking", "ringing", "answered", "talking"):
        test = db.get(TestCall, tests[status].id)
        assert test.status == "failed" and test.detail, status
        assert test.updated_at == now
    assert db.get(TestCall, tests["answered"].id).detail == (
        "The phone was answered, but the call never reached the receptionist.")
    assert db.get(TestCall, tests["ringing"].id).detail == "Keevah's Asterisk never said whether the phone was answered."
    assert db.get(TestCall, tests["recent"].id).status == "ringing"  # not stuck yet
    tenant = db.get(Tenant, tests["ringing"].tenant_id)
    assert test_calls.start(db, resolve_scope(db, super_admin, tenant.id), "201").status == "checking"  # slot free
    assert test_calls.close_stuck(sessionmaker(bind=engine), now=lambda: now) == 0


def test_stuck_check_runs_every_minute(engine, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.services.scheduler import Scheduler

    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")

    async def no_run() -> bool:
        return True

    monkeypatch.setattr(sched, "start", no_run)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    with TestClient(main.create_app()):
        pass
    jobs = {j.name: j for j in sched.jobs}
    assert jobs["test_calls_stuck"].every == timedelta(minutes=1)
    assert jobs["test_calls_stuck"].run() == 0  # a sync job: the scheduler runs it in a thread


# ------------------------------------------------------------------ the claim and the call record


def test_claim_wrong_tenant_fails_test(client, db, wired, admin):
    other = make_tenant(db, "Globex", "globex")
    test, token = ringing(db, wired, admin)
    claim = {"token": token, "tenant_id": other.id, "call_uuid": UUID}
    assert client.post("/internal/test-calls/claim", json=claim).status_code == 403  # loopback + secret only

    resp = client.post("/internal/test-calls/claim", json=claim, headers=SECRET)
    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "reason": "This line is set up for another organisation."}
    after = stored(db, test)
    assert (after.status, after.detail, after.call_uuid) == ("failed", "This line is set up for another organisation.",
                                                            None)
    # The token is spent: the right organisation can't claim it afterwards either.
    assert client.post("/internal/test-calls/claim", json={**claim, "tenant_id": wired.id},
                       headers=SECRET).json()["ok"] is False

    test, token = ringing(db, wired, admin)
    resp = client.post("/internal/test-calls/claim", json={**claim, "token": token, "tenant_id": wired.id},
                       headers=SECRET)
    assert resp.json() == {"ok": True, "reason": None}
    after = stored(db, test)
    assert (after.status, after.call_uuid) == ("talking", UUID)
    # The same call asking again (its first answer was lost on the way) is still this test; any other call isn't.
    again = {**claim, "token": token, "tenant_id": wired.id}
    assert client.post("/internal/test-calls/claim", json=again, headers=SECRET).json() == {"ok": True, "reason": None}
    assert client.post("/internal/test-calls/claim", json={**again, "call_uuid": OTHER_UUID},
                       headers=SECRET).json()["ok"] is False  # once only
    assert stored(db, test).call_uuid == UUID

    unknown = client.post("/internal/test-calls/claim", json={**claim, "token": secrets.token_urlsafe(32)},
                          headers=SECRET)
    assert unknown.json()["ok"] is False and unknown.json()["reason"]


def test_claim_that_fails_on_the_backend_fails_the_test(client, db, wired, admin, monkeypatch):
    """A claim that reached the backend but couldn't be processed: the test ends at once, and the telephony
    service is told no, so it hangs up rather than letting the call through unconfirmed."""
    test, token = ringing(db, wired, admin)

    def broken(*_args):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(test_calls, "claim", broken)
    resp = client.post("/internal/test-calls/claim", json={"token": token, "tenant_id": wired.id, "call_uuid": UUID},
                       headers=SECRET)
    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "reason": "Couldn't confirm the line: try again."}
    after = stored(db, test)
    assert (after.status, after.detail) == ("failed", "Couldn't confirm the line: try again.")


def test_claim_while_still_ringing_or_answered(db, wired, admin):
    # The dialplan can reach the telephony service before Keevah has read Asterisk's "answered".
    test, token = ringing(db, wired, admin)
    assert test_calls.claim(db, token, wired.id, UUID) == test_calls.ClaimResult(True, None)
    db.query(TestCall).delete()
    db.commit()
    test, token = ringing(db, wired, admin)
    test.status = "answered"
    db.commit()
    assert test_calls.claim(db, token, wired.id, OTHER_UUID).ok is True
    assert test_calls.claim(db, "not a token\n", wired.id, OTHER_UUID).ok is False


def _ingest_payload(**overrides):
    return {"call_uuid": UUID, "caller_id": "unknown", "disposition": "completed", "duration_seconds": 75,
            "started_at": utcnow().isoformat(), "ai_summary": "Tried the receptionist.",
            "transcripts": [{"speaker": "ai", "text": "Good morning, Test Corp.", "timestamp_ms": 0}],
            "unanswered_questions": ["Do you deliver to Mars?"], **overrides}


def test_ingest_marks_test_and_skips_tally_and_unanswered(client, db, wired, admin):
    test, token = ringing(db, wired, admin)
    assert client.post("/internal/test-calls/claim", json={"token": token, "tenant_id": wired.id, "call_uuid": UUID},
                       headers=SECRET).json()["ok"] is True

    resp = client.post(f"/internal/calls/ingest?tenant_id={wired.id}", json=_ingest_payload(), headers=SECRET)
    assert resp.status_code == 201
    log = db.scalar(select(CallLog).where(CallLog.call_uuid == UUID))
    assert log.is_test is True
    assert db.scalars(select(CallTally)).all() == []  # not usage
    assert db.scalars(select(KnowledgeQuestion)).all() == []  # not a "Couldn't answer" question
    after = stored(db, test)
    assert (after.status, after.call_log_id) == ("finished", log.id)
    (finished,) = events(db, "test_call.finished")
    assert finished.details == {"target": "201", "outcome": "finished", "call_log_id": log.id}
    assert finished.tenant_id == wired.id
    # A replay changes nothing.
    assert client.post(f"/internal/calls/ingest?tenant_id={wired.id}", json=_ingest_payload(),
                       headers=SECRET).status_code == 200
    assert len(events(db, "test_call.finished")) == 1

    # A real call is still counted, and its unanswered question kept.
    resp = client.post(f"/internal/calls/ingest?tenant_id={wired.id}", json=_ingest_payload(call_uuid=OTHER_UUID),
                       headers=SECRET)
    assert resp.status_code == 201
    assert db.scalar(select(CallLog).where(CallLog.call_uuid == OTHER_UUID)).is_test is False
    assert [t.calls for t in db.scalars(select(CallTally))] == [1]
    assert len(db.scalars(select(KnowledgeQuestion)).all()) == 1


def test_ingest_ignores_another_organisations_test(client, db, wired, admin):
    test, token = ringing(db, wired, admin)
    test_calls.claim(db, token, wired.id, UUID)
    other = make_tenant(db, "Globex", "globex")
    client.post(f"/internal/calls/ingest?tenant_id={other.id}", json=_ingest_payload(), headers=SECRET)
    assert db.scalar(select(CallLog).where(CallLog.call_uuid == UUID)).is_test is False
    assert stored(db, test).status == "talking"


def test_a_long_test_call_closed_as_stuck_still_finishes_with_its_record(client, db, engine, wired, admin):
    test, token = ringing(db, wired, admin)
    test_calls.claim(db, token, wired.id, UUID)
    later = utcnow() + timedelta(minutes=11)
    assert test_calls.close_stuck(sessionmaker(bind=engine), now=lambda: later) == 1
    client.post(f"/internal/calls/ingest?tenant_id={wired.id}", json=_ingest_payload(), headers=SECRET)
    assert db.scalar(select(CallLog).where(CallLog.call_uuid == UUID)).is_test is True
    assert stored(db, test).status == "finished"


# ------------------------------------------------------------------ the audit log: how every test ended


def ended(db) -> list[tuple[int, dict]]:
    return [(e.target_id, e.details) for e in events(db, "test_call.finished")]


async def test_every_way_the_dial_ends_is_audited_with_its_outcome(db, engine, wired, admin):
    unanswered = test_calls.start(db, resolve_scope(db, admin, wired.id), "201")
    ticks = iter([100.0, 125.0])
    await run(unanswered.id, engine, ami_factory=lambda: ScriptedManager(originate=AmiError("Originate failed")),
              clock=lambda: next(ticks))
    turned_down = test_calls.start(db, resolve_scope(db, admin, wired.id), "202")
    ticks = iter([100.0, 101.5])
    await run(turned_down.id, engine, ami_factory=lambda: ScriptedManager(originate=AmiError("Originate failed")),
              clock=lambda: next(ticks))
    no_manager = test_calls.start(db, resolve_scope(db, admin, wired.id), "203")
    await run(no_manager.id, engine, ami_factory=lambda: None)
    answered = test_calls.start(db, resolve_scope(db, admin, wired.id), "204")
    await run(answered.id, engine, ami_factory=lambda: ScriptedManager())  # "answered": not over yet

    assert ended(db) == [
        (str(unanswered.id), {"target": "201", "outcome": "no_answer", "detail": "Nobody answered within 25 seconds."}),
        (str(turned_down.id), {"target": "202", "outcome": "failed", "detail": test_calls.TURNED_DOWN}),
        (str(no_manager.id), {"target": "203", "outcome": "failed", "detail": test_calls.NO_MANAGER}),
    ]
    assert all(e.tenant_id == wired.id and e.actor_id is None for e in events(db, "test_call.finished"))


def test_a_test_ended_by_its_claim_the_clean_up_or_its_record_is_audited(client, db, engine, wired, admin):
    other = make_tenant(db, "Globex", "globex")
    wrong, token = ringing(db, wired, admin, "201")
    client.post("/internal/test-calls/claim", json={"token": token, "tenant_id": other.id, "call_uuid": UUID},
                headers=SECRET)
    unconfirmed, token = ringing(db, wired, admin, "202")
    test_calls.unconfirmed(db, token, UUID)
    stuck, _ = ringing(db, wired, admin, "203")
    assert test_calls.close_stuck(sessionmaker(bind=engine), now=lambda: utcnow() + timedelta(minutes=11)) == 1
    finished, token = ringing(db, wired, admin, "204")
    client.post("/internal/test-calls/claim", json={"token": token, "tenant_id": wired.id, "call_uuid": UUID},
                headers=SECRET)
    client.post(f"/internal/calls/ingest?tenant_id={wired.id}", json=_ingest_payload(), headers=SECRET)
    log = db.scalar(select(CallLog).where(CallLog.call_uuid == UUID))

    assert ended(db) == [
        (str(wrong.id), {"target": "201", "outcome": "failed", "detail": test_calls.WRONG_ORGANISATION}),
        (str(unconfirmed.id), {"target": "202", "outcome": "failed", "detail": test_calls.UNCONFIRMED}),
        (str(stuck.id), {"target": "203", "outcome": "failed", "detail": test_calls.STUCK["ringing"]}),
        (str(finished.id), {"target": "204", "outcome": "finished", "call_log_id": log.id}),
    ]
    # Ending twice is said once: a claim or a clean-up that finds the test already over audits nothing.
    test_calls.unconfirmed(db, token, OTHER_UUID)
    assert test_calls.close_stuck(sessionmaker(bind=engine), now=lambda: utcnow() + timedelta(minutes=30)) == 0
    assert len(ended(db)) == 4


# ------------------------------------------------------------------ the summary email, and the System page


def test_test_call_email_always_sent_with_prefix(db, engine, tenant, mail_server):
    tenant.notification_email, tenant.email_trigger = "desk@acme.example.com", "action_required"
    db.commit()
    normal = make_call_log(db, tenant, action_items=[])  # a plain completed call: not "action required"
    send_call_summary_job(tenant.id, normal.id, db_engine=engine)
    assert mail_server == []

    test = make_call_log(db, tenant, is_test=True, action_items=[])
    send_call_summary_job(tenant.id, test.id, db_engine=engine)
    (mail,) = mail_server
    assert mail["to"] == "desk@acme.example.com"
    assert mail["subject"].startswith("[Test call] [Test Corp] Call from ")


def test_ai_problems_leave_out_test_calls(db, tenant):
    make_call_log(db, tenant, started_at=utcnow(), end_reason="connect_failed", is_test=True)
    assert system_status.check_ai_problems(db).status == "ok"
    assert system_status.check_ai_problems(db, tenant.id).status == "ok"
    make_call_log(db, tenant, started_at=utcnow(), end_reason="connect_failed")
    assert system_status.check_ai_problems(db).status == "warning"


def test_example_manager_user_may_run_the_trunk_lookups():
    text = (Path(__file__).parent.parent / "asterisk" / "manager.conf.example").read_text()
    lines = [line.split(";")[0].strip() for line in text.splitlines()]
    assert "write = call,originate,system,reporting" in lines  # Asterisk checks actions against write, not read

