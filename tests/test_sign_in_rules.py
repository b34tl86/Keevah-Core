"""Password rules and how long sign-ins last: set by a super admin, applied from the next password or sign-in."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from backend.database import utcnow
from backend.models import AuditEvent, UserSession
from tests.conftest import DEFAULT_PASSWORD, csrf_headers, login

H = {"X-CSRF-Token": "test-csrf-token"}
DEFAULTS = {"lockout_threshold": 10, "lockout_minutes": 15, "password_min_length": 12,
            "password_require_mix": True, "access_minutes": 15, "session_days": 7, "require_two_step_for_admins": False}
RELAXED = {**DEFAULTS, "password_min_length": 8, "password_require_mix": False}


def set_policy(client, **changes):
    resp = client.put("/api/system/security-policy", json={**DEFAULTS, **changes}, headers=H)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_the_policy_starts_at_the_old_fixed_rules_and_changes_are_audited(super_admin_client, db):
    assert super_admin_client.get("/api/system/security-policy").json() == DEFAULTS
    assert set_policy(super_admin_client, session_days=30, password_min_length=16)["session_days"] == 30
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="settings.security_policy_updated").all()
    assert (event.details["before"]["session_days"], event.details["after"]["session_days"]) == (7, 30)
    # Named like a secret, but it's a rule: a change to it must be visible in the audit log.
    assert event.details["after"]["password_min_length"] == 16


@pytest.mark.parametrize("changes", [
    {"password_min_length": 7}, {"password_min_length": 65},
    {"access_minutes": 4}, {"access_minutes": 241},
    {"session_days": 0}, {"session_days": 91},
    {"password_require_mix": "yes"},
])
def test_unsafe_or_unworkable_rules_are_refused(super_admin_client, changes):
    assert super_admin_client.put("/api/system/security-policy", json={**DEFAULTS, **changes},
                                  headers=H).status_code == 422


def test_every_signed_in_user_can_read_the_password_rules(viewer_client):
    assert viewer_client.get("/auth/password-rules").json() == {"min_length": 12, "require_mix": True}


def test_new_users_get_passwords_under_the_current_rules(super_admin_client, admin_client, tenant):
    user = {"email": "desk@acme.example.com", "password": "plainpassword", "full_name": "Front Desk",
            "role": "viewer"}
    refused = admin_client.post("/api/users", json=user, headers=H)
    assert refused.status_code == 422
    assert refused.json()["detail"][0]["loc"] == ["body", "password"]  # shown under the password field
    super_admin_client.put("/api/system/security-policy", json=RELAXED, headers=H)
    assert admin_client.post("/api/users", json=user, headers=H).status_code == 201


def test_password_resets_and_changes_follow_the_rules(super_admin_client, app, admin, viewer):
    super_admin_client.put("/api/system/security-policy", json={**DEFAULTS, "password_min_length": 20}, headers=H)
    reset = super_admin_client.put(f"/api/users/{viewer.id}", json={"password": "N3w!Passw0rd-2026"}, headers=H)
    assert reset.status_code == 422  # 17 characters, the rule now says 20
    desk = TestClient(app)
    login(desk, admin.email)
    change = desk.post("/auth/password", json={"current_password": DEFAULT_PASSWORD,
                                               "new_password": "N3w!Passw0rd-2026"}, headers=csrf_headers(desk))
    assert change.status_code == 422
    longer = desk.post("/auth/password", json={"current_password": DEFAULT_PASSWORD,
                                               "new_password": "N3w!Passw0rd-2026-long"}, headers=csrf_headers(desk))
    assert longer.status_code == 200


def test_sign_ins_last_as_long_as_the_policy_says(super_admin_client, app, db, admin):
    set_policy(super_admin_client, access_minutes=60, session_days=30)
    desk = TestClient(app)
    resp = login(desk, admin.email)
    cookies = {c.split("=")[0]: c for c in resp.headers.get_list("set-cookie")}
    assert "Max-Age=3600" in cookies["access_token"]
    assert f"Max-Age={30 * 86400}" in cookies["refresh_token"]
    db.expire_all()
    session = db.query(UserSession).filter_by(user_id=admin.id).one()
    assert abs(session.expires_at - (utcnow() + timedelta(days=30))) < timedelta(minutes=1)
