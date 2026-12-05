"""Return calls: the switch-on check, the status and Reconnect routes, and the stop that new credentials clear."""
from datetime import timedelta

from sqlalchemy import select

from backend.database import utcnow
from backend.models import AuditEvent, ReturnCallLink
from backend.services import ami_events
from backend.services.ami_events import SIGN_IN_REFUSED
from backend.services.crypto import encrypt_value
from backend.services.return_call_listener import NO_RECORDS_WARNING, set_state, status

H = {"X-CSRF-Token": "test-csrf-token"}


def fake_check(ok, message, calls=None):
    async def check(*args, **kwargs):
        if calls is not None:
            calls.append(args)
        return ok, message
    return check


def audit_events(db, action):
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)).all()


def test_switching_on_checks_the_sign_in_first(owner_client, db, tenant, monkeypatch):
    tenant.ami_password_enc = encrypt_value("the-secret")
    db.commit()
    monkeypatch.setattr(ami_events, "check_cdr_login", fake_check(False, SIGN_IN_REFUSED))
    r = owner_client.put(f"/api/tenants/{tenant.id}", json={"return_calls_enabled": True}, headers=H)
    assert r.status_code == 422
    assert r.json()["detail"] == [{"loc": ["body", "return_calls_enabled"], "msg": SIGN_IN_REFUSED, "type": "value_error"}]
    db.refresh(tenant)
    assert tenant.return_calls_enabled is False
    assert audit_events(db, "tenant.updated") == []


def test_switching_on_with_a_good_sign_in_saves_and_audits(owner_client, db, tenant, monkeypatch):
    tenant.ami_password_enc = encrypt_value("the-secret")
    db.commit()
    calls = []
    monkeypatch.setattr(ami_events, "check_cdr_login", fake_check(True, "Connected and authenticated", calls))
    r = owner_client.put(f"/api/tenants/{tenant.id}", json={"return_calls_enabled": True}, headers=H)
    assert r.status_code == 200
    db.refresh(tenant)
    assert tenant.return_calls_enabled is True
    (event,) = audit_events(db, "tenant.updated")
    assert event.details["changes"]["return_calls_enabled"] == [False, True]
    assert calls == [("127.0.0.1", 5038, "ami", "the-secret")]


def test_switching_on_clears_an_old_stop(owner_client, db, tenant, monkeypatch):
    tenant.ami_password_enc = encrypt_value("the-secret")
    db.commit()
    set_state(db, tenant.id, "stopped", SIGN_IN_REFUSED)
    monkeypatch.setattr(ami_events, "check_cdr_login", fake_check(True, "ok"))
    assert owner_client.put(f"/api/tenants/{tenant.id}", json={"return_calls_enabled": True}, headers=H).status_code == 200
    db.expire_all()
    assert db.get(ReturnCallLink, tenant.id).state == "connecting"


def test_saving_the_form_unchanged_does_not_check_again(owner_client, db, tenant, monkeypatch):
    tenant.return_calls_enabled = True
    db.commit()
    calls = []
    monkeypatch.setattr(ami_events, "check_cdr_login", fake_check(False, "never asked", calls))
    r = owner_client.put(f"/api/tenants/{tenant.id}", json={"return_calls_enabled": True}, headers=H)
    assert r.status_code == 200 and calls == []


def test_status_is_off_then_shows_the_link(owner_client, db, tenant):
    assert owner_client.get(f"/api/tenants/{tenant.id}/return-calls").json()["state"] == "off"
    tenant.return_calls_enabled = True
    db.commit()
    assert owner_client.get(f"/api/tenants/{tenant.id}/return-calls").json()["state"] == "connecting"
    set_state(db, tenant.id, "stopped", SIGN_IN_REFUSED)
    body = owner_client.get(f"/api/tenants/{tenant.id}/return-calls").json()
    assert body == {"enabled": True, "state": "stopped", "detail": SIGN_IN_REFUSED, "last_event_at": None,
                    "events_24h": 0, "no_records_warning": None}


def test_no_records_warning_after_24_hours_connected(db, tenant):
    tenant.return_calls_enabled = True
    now = utcnow()
    set_state(db, tenant.id, "connected")
    link = db.get(ReturnCallLink, tenant.id)
    link.updated_at = now - timedelta(hours=25)
    db.commit()
    shown = status(db, tenant, now)
    assert shown["no_records_warning"] == NO_RECORDS_WARNING and shown["events_24h"] == 0
    link.updated_at = now - timedelta(hours=23)
    db.commit()
    assert status(db, tenant, now)["no_records_warning"] is None


def test_an_event_resets_the_quiet_time_and_old_events_stop_counting(db, tenant):
    tenant.return_calls_enabled = True
    now = utcnow()
    set_state(db, tenant.id, "connected")
    link = db.get(ReturnCallLink, tenant.id)
    link.updated_at, link.last_event_at, link.events_24h = now - timedelta(hours=30), now - timedelta(hours=2), 5
    db.commit()
    shown = status(db, tenant, now)
    assert shown["no_records_warning"] is None and shown["events_24h"] == 5
    link.last_event_at = now - timedelta(hours=26)
    db.commit()
    shown = status(db, tenant, now)
    assert shown["events_24h"] == 0 and shown["no_records_warning"] == NO_RECORDS_WARNING


def test_reconnect_clears_the_stop_and_is_audited(owner_client, db, tenant):
    tenant.return_calls_enabled = True
    db.commit()
    set_state(db, tenant.id, "stopped", SIGN_IN_REFUSED)
    r = owner_client.post(f"/api/tenants/{tenant.id}/return-calls/reconnect", headers=H)
    assert r.status_code == 200 and r.json()["state"] == "connecting" and r.json()["detail"] is None
    assert len(audit_events(db, "return_calls.reconnected")) == 1


def test_changing_the_ami_password_clears_the_stop(owner_client, db, tenant):
    set_state(db, tenant.id, "stopped", SIGN_IN_REFUSED)
    assert owner_client.put(f"/api/tenants/{tenant.id}", json={"ami_password": "new"}, headers=H).status_code == 200
    db.expire_all()
    assert db.get(ReturnCallLink, tenant.id).state == "connecting"


def test_changing_the_address_clears_the_stop(owner_client, db, tenant):
    set_state(db, tenant.id, "stopped", SIGN_IN_REFUSED)
    assert owner_client.put(f"/api/tenants/{tenant.id}", json={"pbx_host": "10.0.0.9"}, headers=H).status_code == 200
    db.expire_all()
    assert db.get(ReturnCallLink, tenant.id).state == "connecting"


def test_saving_the_same_password_keeps_the_stop(owner_client, db, tenant):
    tenant.ami_password_enc = encrypt_value("same")
    db.commit()
    set_state(db, tenant.id, "stopped", SIGN_IN_REFUSED)
    assert owner_client.put(f"/api/tenants/{tenant.id}", json={"ami_password": "same"}, headers=H).status_code == 200
    db.expire_all()
    assert db.get(ReturnCallLink, tenant.id).state == "stopped"


def test_reconnect_is_rate_limited(owner_client, tenant):
    codes = [owner_client.post(f"/api/tenants/{tenant.id}/return-calls/reconnect", headers=H).status_code
             for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_switching_on_with_an_unreadable_stored_password_asks_for_it_again(owner_client, db, tenant, monkeypatch):
    calls = []
    monkeypatch.setattr(ami_events, "check_cdr_login", fake_check(True, "ok", calls))
    r = owner_client.put(f"/api/tenants/{tenant.id}", json={"return_calls_enabled": True}, headers=H)  # "enc" isn't a token
    assert r.status_code == 422 and calls == []
    assert r.json()["detail"][0]["loc"] == ["body", "return_calls_enabled"] and "Enter it again" in r.json()["detail"][0]["msg"]


def test_saving_the_same_password_leaves_the_stored_token_alone(owner_client, db, tenant):
    tenant.ami_password_enc = encrypt_value("same")
    db.commit()
    token = tenant.ami_password_enc
    r = owner_client.put(f"/api/tenants/{tenant.id}", json={"ami_password": "same", "pbx_host": tenant.pbx_host},
                         headers=H)
    assert r.status_code == 200
    db.expire_all()
    assert db.get(type(tenant), tenant.id).ami_password_enc == token  # the listener's key is unchanged: no restart
    assert audit_events(db, "tenant.updated") == []
