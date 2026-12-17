"""Pressing 0 to reach a person is a per-organisation switch, off until an admin turns it on."""
from backend.models import AuditEvent
from tests.test_internal_router import SECRET

H = {"X-CSRF-Token": "test-csrf-token"}


def test_it_is_off_by_default(admin_client, tenant):
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["press_zero_enabled"] is False


def test_admins_can_turn_it_on_and_the_change_is_audited(admin_client, db, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"press_zero_enabled": True}, headers=H)
    assert resp.status_code == 200 and resp.json()["press_zero_enabled"] is True
    (event,) = db.query(AuditEvent).filter_by(action="tenant.updated").all()
    assert event.details["changes"] == {"press_zero_enabled": [False, True]}


def test_the_telephony_service_is_told_the_switch(client, db, tenant):
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["press_zero_enabled"] is False
    tenant.press_zero_enabled = True
    db.commit()
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["press_zero_enabled"] is True
