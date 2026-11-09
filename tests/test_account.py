"""My account: changing your own password and signing out other devices."""
from fastapi.testclient import TestClient

from backend.models import AuditEvent
from tests.conftest import DEFAULT_PASSWORD, authenticate, csrf_headers, login

NEW_PASSWORD = "N3w!Passw0rd-2026"
H = {"X-CSRF-Token": "test-csrf-token"}


def _change(client, current, new):
    return client.post("/auth/password", json={"current_password": current, "new_password": new},
                       headers=csrf_headers(client))


def test_changing_your_password_needs_the_current_one(app, admin):
    desk = TestClient(app)
    login(desk, admin.email)
    assert _change(desk, "Not!MyPassword1", NEW_PASSWORD).status_code == 400
    assert _change(desk, DEFAULT_PASSWORD, NEW_PASSWORD).status_code == 200
    assert login(TestClient(app), admin.email, NEW_PASSWORD).status_code == 200
    assert login(TestClient(app), admin.email, DEFAULT_PASSWORD).status_code == 401


def test_changing_your_password_signs_out_other_devices_but_not_this_one(app, admin):
    desk, phone = TestClient(app), TestClient(app)
    login(desk, admin.email)
    login(phone, admin.email)
    assert _change(desk, DEFAULT_PASSWORD, NEW_PASSWORD).status_code == 200
    assert desk.get("/auth/me").status_code == 200
    assert phone.get("/auth/me").status_code == 401


def test_new_password_must_meet_the_policy_and_differ(app, admin):
    desk = TestClient(app)
    login(desk, admin.email)
    assert _change(desk, DEFAULT_PASSWORD, "short").status_code == 422
    assert _change(desk, DEFAULT_PASSWORD, DEFAULT_PASSWORD).status_code == 422


def test_password_changes_are_audited(app, db, admin):
    desk = TestClient(app)
    login(desk, admin.email)
    _change(desk, "Not!MyPassword1", NEW_PASSWORD)
    _change(desk, DEFAULT_PASSWORD, NEW_PASSWORD)
    db.expire_all()
    events = [(e.action, e.outcome) for e in db.query(AuditEvent).filter(AuditEvent.action.like("auth.password%"))]
    assert events == [("auth.password_change_failed", "failure"), ("auth.password_changed", "success")]


def test_wrong_current_password_attempts_are_rate_limited(app, admin):
    desk = TestClient(app)
    login(desk, admin.email)
    codes = [_change(desk, "Not!MyPassword1", NEW_PASSWORD).status_code for _ in range(6)]
    assert codes[-1] == 429


def test_admins_cannot_change_their_own_password_through_user_management(admin_client, admin):
    resp = admin_client.put(f"/api/tenants/{admin.tenant_id}/members/{admin.id}/account", json={"password": NEW_PASSWORD}, headers=H)
    assert resp.status_code == 400
    assert "My account" in resp.json()["detail"]


def test_sessions_list_shows_each_device_and_marks_this_one(app, admin):
    desk, phone = TestClient(app), TestClient(app)
    login(desk, admin.email)
    login(phone, admin.email)
    sessions = desk.get("/auth/sessions").json()
    assert len(sessions) == 2
    assert sum(s["current"] for s in sessions) == 1
    assert set(sessions[0]) == {"id", "created_at", "last_used_at", "current", "device", "ip"}


def test_sign_out_other_devices(app, admin):
    desk, phone = TestClient(app), TestClient(app)
    login(desk, admin.email)
    login(phone, admin.email)
    resp = desk.post("/auth/sessions/revoke-others", headers=csrf_headers(desk))
    assert resp.status_code == 200 and resp.json() == {"ended": 1}
    assert desk.get("/auth/me").status_code == 200
    assert phone.get("/auth/me").status_code == 401


def test_account_endpoints_need_a_session(client):
    assert client.get("/auth/sessions").status_code == 401
    assert _change(client, DEFAULT_PASSWORD, NEW_PASSWORD).status_code == 401


def test_session_ids_in_the_list_are_not_the_real_session_ids(app, db, admin):
    from backend.models import UserSession

    authenticate(client := TestClient(app), admin)
    listed = {s["id"] for s in client.get("/auth/sessions").json()}
    real = {s.id for s in db.query(UserSession).filter_by(user_id=admin.id)}
    assert listed and not listed & real
