"""Turning two-step sign-in on and off from My account, recovery codes, and an administrator's reset."""
import base64

import pytest
from fastapi.testclient import TestClient

from backend.models import AuditEvent, RecoveryCode, UserFactor
from backend.services import totp
from tests.conftest import (
    DEFAULT_PASSWORD,
    authenticate,
    csrf_headers,
    enrol_two_step,
    login,
    totp_code,
)

H = {"X-CSRF-Token": "test-csrf-token"}


def _set_up(client):
    resp = client.post("/auth/two-step/setup", json={"current_password": DEFAULT_PASSWORD}, headers=H)
    assert resp.status_code == 200, resp.text
    return resp.json()["secret"]


# ------------------------------------------------------------------ the TOTP algorithm

@pytest.mark.parametrize(("at", "expected"), [(59, "94287082"), (1111111109, "07081804"), (1234567890, "89005924"),
                                              (2000000000, "69279037"), (20000000000, "65353130")])
def test_codes_match_the_rfc_6238_test_values(at, expected):
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp.code_at(secret, at // 30, digits=8) == expected


def test_a_code_from_the_step_either_side_is_accepted_and_reuse_is_refused():
    secret = totp.new_secret()
    now = 1_000_000_000
    step = totp.current_step(now)
    assert totp.verify(secret, totp.code_at(secret, step - 1), now=now) == step - 1
    assert totp.verify(secret, totp.code_at(secret, step + 1), now=now) == step + 1
    assert totp.verify(secret, totp.code_at(secret, step + 2), now=now) is None
    assert totp.verify(secret, totp.code_at(secret, step), now=now, last_step=step) is None
    assert totp.verify(secret, "12345", now=now) is None and totp.verify(secret, "abcdef", now=now) is None


# ------------------------------------------------------------------ My account

def test_setting_up_needs_the_password_and_a_code_from_the_app(admin_client, db, admin):
    refused = admin_client.post("/auth/two-step/setup", json={"current_password": "Wrong!Pass123"}, headers=H)
    assert refused.status_code == 400
    secret = _set_up(admin_client)
    assert admin_client.get("/auth/two-step").json()["enabled"] is False  # not until a code proves it
    assert admin_client.post("/auth/two-step/enable", json={"code": "000000"}, headers=H).status_code == 400
    resp = admin_client.post("/auth/two-step/enable", json={"code": totp_code(secret)}, headers=H)
    assert resp.status_code == 200 and len(resp.json()["recovery_codes"]) == 10
    state = admin_client.get("/auth/two-step").json()
    assert state["enabled"] and state["recovery_codes_remaining"] == 10 and state["required"] is False


def test_the_secret_is_encrypted_and_codes_are_not_stored_in_plain(admin_client, db, admin):
    secret = _set_up(admin_client)
    codes = admin_client.post("/auth/two-step/enable", json={"code": totp_code(secret)}, headers=H).json()["recovery_codes"]
    db.expire_all()
    factor = db.query(UserFactor).filter_by(user_id=admin.id).one()
    assert secret not in factor.secret_enc
    stored = {r.code_hash for r in db.query(RecoveryCode).filter_by(user_id=admin.id)}
    assert not any(c.replace("-", "") in h for c in codes for h in stored)


def test_turning_it_on_signs_out_other_devices(app, db, admin):
    desk, phone = TestClient(app), TestClient(app)
    login(desk, admin.email)
    login(phone, admin.email)
    secret = desk.post("/auth/two-step/setup", json={"current_password": DEFAULT_PASSWORD},
                       headers=csrf_headers(desk)).json()["secret"]
    desk.post("/auth/two-step/enable", json={"code": totp_code(secret)}, headers=csrf_headers(desk))
    assert desk.get("/auth/me").status_code == 200
    assert phone.get("/auth/me").status_code == 401


def test_turning_it_off_needs_the_password_and_a_code(admin_client, db, admin):
    secret = enrol_two_step(db, admin)
    wrong_code = {"current_password": DEFAULT_PASSWORD, "code": "000000"}
    assert admin_client.post("/auth/two-step/disable", json=wrong_code, headers=H).status_code == 400
    body = {"current_password": DEFAULT_PASSWORD, "code": totp_code(secret)}
    resp = admin_client.post("/auth/two-step/disable", json=body, headers=H)
    assert resp.status_code == 200 and resp.json()["enabled"] is False
    db.expire_all()
    assert db.query(UserFactor).filter_by(user_id=admin.id).count() == 0


def test_it_cannot_be_turned_off_when_required(admin_client, db, admin):
    from tests.test_two_step_login import _require_two_step

    secret = enrol_two_step(db, admin)
    _require_two_step(db)
    body = {"current_password": DEFAULT_PASSWORD, "code": totp_code(secret)}
    resp = admin_client.post("/auth/two-step/disable", json=body, headers=H)
    assert resp.status_code == 403
    assert admin_client.get("/auth/two-step").json()["required"] is True


def test_new_recovery_codes_replace_the_old_ones(admin_client, db, admin):
    from backend.services import recovery_codes

    secret = enrol_two_step(db, admin)
    old = recovery_codes.generate(db, admin)
    db.commit()
    body = {"current_password": DEFAULT_PASSWORD, "code": totp_code(secret)}
    new = admin_client.post("/auth/two-step/recovery-codes", json=body, headers=H).json()["recovery_codes"]
    assert set(new).isdisjoint(old)
    db.expire_all()
    assert not recovery_codes.redeem(db, admin, old[0]) and recovery_codes.redeem(db, admin, new[0])


def test_changes_are_audited(admin_client, db, admin):
    secret = _set_up(admin_client)
    admin_client.post("/auth/two-step/enable", json={"code": totp_code(secret)}, headers=H)
    db.expire_all()
    assert db.query(AuditEvent).filter_by(action="auth.two_step_enabled", actor_id=admin.id).count() == 1


# ------------------------------------------------------------------ administrators

def test_an_admin_can_reset_someone_in_their_organisation(admin_client, app, db, viewer):
    enrol_two_step(db, viewer)
    theirs = authenticate(TestClient(app), viewer)
    assert admin_client.post(f"/api/tenants/{viewer.tenant_id}/members/{viewer.id}/two-step/reset",
                             headers=H).status_code == 204
    assert theirs.get("/auth/me").status_code == 401  # signed out everywhere
    db.expire_all()
    assert db.query(UserFactor).filter_by(user_id=viewer.id).count() == 0
    assert db.query(AuditEvent).filter_by(action="user.two_step_reset", target_id=str(viewer.id)).count() == 1
    listed = {u["user_id"]: u for u in admin_client.get(f"/api/tenants/{viewer.tenant_id}/members").json()}
    assert listed[viewer.id]["two_step_enabled"] is False


def test_admins_cannot_reset_their_own_or_another_organisations(admin_client, db, admin):
    from backend.models import UserRole
    from tests.conftest import make_tenant, make_user

    assert admin_client.post(f"/api/tenants/{admin.tenant_id}/members/{admin.id}/two-step/reset",
                             headers=H).status_code == 400
    other = make_user(db, "x@other.com", UserRole.viewer, make_tenant(db, "Other", "other"))
    enrol_two_step(db, other)
    assert admin_client.post(f"/api/tenants/{admin.tenant_id}/members/{other.id}/two-step/reset",
                             headers=H).status_code == 404


def test_the_user_list_shows_who_uses_two_step(admin_client, db, viewer):
    enrol_two_step(db, viewer)
    listed = {u["user_id"]: u for u in admin_client.get(f"/api/tenants/{viewer.tenant_id}/members").json()}
    assert listed[viewer.id]["two_step_enabled"] is True


def test_the_server_command_resets_someone_when_no_admin_can(db, super_admin, app):
    from scripts.reset_two_step import reset

    enrol_two_step(db, super_admin)
    client = authenticate(TestClient(app), super_admin)
    assert reset(db, super_admin.email.upper()) is True
    assert client.get("/auth/me").status_code == 401  # signed out everywhere
    assert reset(db, super_admin.email) is False  # nothing left to do
    with pytest.raises(LookupError):
        reset(db, "nobody@example.com")


def test_my_account_code_checks_respect_the_account_lockout(admin_client, db, admin):
    """Not just the per-address rate limit: guesses from many addresses still lock the account."""
    from backend.middleware.rate_limit import limiter

    secret = enrol_two_step(db, admin)
    wrong = {"current_password": DEFAULT_PASSWORD, "code": "000000"}
    for _ in range(10):  # the default lockout threshold
        limiter.reset()  # as if each guess came from a different address
        assert admin_client.post("/auth/two-step/disable", json=wrong, headers=H).status_code == 400
    limiter.reset()
    right = {"current_password": DEFAULT_PASSWORD, "code": totp_code(secret)}
    resp = admin_client.post("/auth/two-step/disable", json=right, headers=H)
    assert resp.status_code == 429 and "Too many failed sign-in attempts" in resp.json()["detail"]
