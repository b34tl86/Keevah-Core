"""Signing in with two-step sign-in: password first, then a code; no session until both are right."""
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import (
    AuditEvent,
    LoginChallenge,
    MemberRole,
    Membership,
    UserSession,
)
from backend.services import totp
from backend.services.security_policy import SecurityPolicy, requires_two_step
from tests.conftest import (
    DEFAULT_PASSWORD,
    add_membership,
    csrf_headers,
    enrol_two_step,
    login,
    totp_code,
)

H = {"X-CSRF-Token": "test-csrf-token"}


def _verify(client, code, method="totp"):
    return client.post("/auth/login/verify", json={"code": code, "method": method}, headers=csrf_headers(client))


def _require_two_step(db, on=True):
    from backend.models import SystemSetting
    from backend.services.security_policy import KEY, SecurityPolicy

    db.merge(SystemSetting(key=KEY, value={**SecurityPolicy().model_dump(), "require_two_step_for_admins": on}))
    db.commit()


def test_without_two_step_sign_in_is_unchanged(app, admin):
    desk = TestClient(app)
    resp = login(desk, admin.email)
    assert resp.status_code == 200 and resp.json()["status"] == "signed_in"
    assert desk.get("/auth/me").status_code == 200


def test_the_password_alone_gives_no_session(app, db, admin):
    enrol_two_step(db, admin)
    desk = TestClient(app)
    resp = login(desk, admin.email)
    assert resp.json() == {"status": "two_step_required", "methods": ["totp", "recovery_code"]}
    assert "access_token" not in resp.cookies and "refresh_token" not in resp.cookies
    assert desk.get("/auth/me").status_code == 401
    assert desk.post("/auth/refresh", headers=csrf_headers(desk)).status_code == 401
    assert db.query(UserSession).filter_by(user_id=admin.id).count() == 0


def test_the_right_code_signs_in_and_records_the_device(app, db, admin):
    secret = enrol_two_step(db, admin)
    desk = TestClient(app, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) Chrome/130.0 Safari/537.36"})
    login(desk, admin.email)
    resp = _verify(desk, totp_code(secret))
    assert resp.status_code == 200 and resp.json()["status"] == "signed_in"
    assert desk.get("/auth/me").status_code == 200
    db.expire_all()
    session = db.query(UserSession).filter_by(user_id=admin.id).one()
    assert session.device_label == "Chrome on macOS"
    assert db.query(LoginChallenge).count() == 0


def test_a_code_works_only_once(app, db, admin):
    secret = enrol_two_step(db, admin)
    code = totp_code(secret)
    first = TestClient(app)
    login(first, admin.email)
    assert _verify(first, code).status_code == 200
    second = TestClient(app)
    login(second, admin.email)
    assert _verify(second, code).status_code == 401


def test_wrong_codes_count_toward_the_account_lockout(app, db, admin):
    secret = enrol_two_step(db, admin)
    for _ in range(2):  # two challenges of five tries: ten failures, the default lockout threshold
        desk = TestClient(app)
        login(desk, admin.email)
        codes = [_verify(desk, "000000").status_code for _ in range(5)]
        assert codes == [401, 401, 401, 401, 410]  # the fifth wrong code ends this sign-in
    desk = TestClient(app)
    assert login(desk, admin.email).status_code == 429  # even the right password is now refused
    db.expire_all()
    assert db.query(AuditEvent).filter_by(action="auth.two_step_failed").count() == 10
    assert totp.verify(secret, totp_code(secret)) is not None  # the secret itself is unchanged


def test_a_challenge_expires(app, db, admin):
    from datetime import timedelta

    from backend.services import login_challenge

    secret = enrol_two_step(db, admin)
    desk = TestClient(app)
    login(desk, admin.email)
    from backend.database import utcnow

    challenge = db.query(LoginChallenge).one()
    challenge.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert _verify(desk, totp_code(secret)).status_code == 410
    assert login_challenge.TTL == timedelta(minutes=10)


def test_a_recovery_code_works_once(app, db, admin):
    from backend.services import recovery_codes

    enrol_two_step(db, admin)
    codes = recovery_codes.generate(db, admin)
    db.commit()
    desk = TestClient(app)
    login(desk, admin.email)
    resp = _verify(desk, codes[0].lower(), method="recovery_code")  # case and dashes don't matter
    assert resp.status_code == 200 and resp.json()["recovery_codes_remaining"] == 9
    again = TestClient(app)
    login(again, admin.email)
    assert _verify(again, codes[0], method="recovery_code").status_code == 401


def test_the_challenge_cookie_is_not_a_session(app, db, admin):
    enrol_two_step(db, admin)
    desk = TestClient(app)
    login(desk, admin.email)
    challenge = desk.cookies.get("login_challenge")
    assert challenge
    desk.cookies.set("access_token", challenge, domain="testserver.local", path="/")
    assert desk.get("/auth/me").status_code == 401


def test_a_deactivated_user_cannot_finish_signing_in(app, db, admin):
    secret = enrol_two_step(db, admin)
    desk = TestClient(app)
    login(desk, admin.email)
    admin.is_active = False
    db.commit()
    assert _verify(desk, totp_code(secret)).status_code == 410


def test_someone_switched_off_in_their_organisation_cannot_finish_signing_in(app, db, admin):
    secret = enrol_two_step(db, admin)
    desk = TestClient(app)
    login(desk, admin.email)
    (membership,) = db.scalars(select(Membership).where(Membership.user_id == admin.id))
    membership.is_active = False  # their only organisation switched them off while the code was being typed
    db.commit()
    assert _verify(desk, totp_code(secret)).status_code == 410


# ------------------------------------------------------------------ required for admins

def test_a_required_admin_sets_two_step_up_before_getting_a_session(app, db, admin):
    _require_two_step(db)
    desk = TestClient(app)
    resp = login(desk, admin.email)
    assert resp.json() == {"status": "two_step_setup_required"}
    assert desk.get("/auth/me").status_code == 401
    setup = desk.post("/auth/login/enrol/start", headers=csrf_headers(desk))
    assert setup.status_code == 200 and setup.headers["cache-control"] == "no-store"
    secret = setup.json()["secret"]
    assert setup.json()["otpauth_uri"].startswith("otpauth://totp/Keevah%3Aadmin%40test.com?secret=")
    assert desk.post("/auth/login/enrol/confirm", json={"code": "000000"}, headers=csrf_headers(desk)).status_code == 401
    done = desk.post("/auth/login/enrol/confirm", json={"code": totp_code(secret)}, headers=csrf_headers(desk))
    assert done.status_code == 200 and len(done.json()["recovery_codes"]) == 10
    assert desk.get("/auth/me").status_code == 200


def test_viewers_are_never_required(app, db, viewer):
    _require_two_step(db)
    assert login(TestClient(app), viewer.email).json()["status"] == "signed_in"


def test_two_step_is_required_of_operators_owners_and_admins_only(db, super_admin, owner, admin, manager, staff):
    policy = SecurityPolicy(require_two_step_for_admins=True)
    assert [requires_two_step(db, policy, u) for u in (super_admin, owner, admin, manager, staff)] == [
        True, True, True, False, False]
    assert not any(requires_two_step(db, SecurityPolicy(), u) for u in (super_admin, owner, admin))  # the rule off


def test_an_owner_or_admin_switched_off_there_is_not_held_to_it(db, owner, staff, tenant, bluebay):
    policy = SecurityPolicy(require_two_step_for_admins=True)
    db.scalars(select(Membership).where(Membership.user_id == owner.id)).one().is_active = False
    db.commit()
    add_membership(db, staff, bluebay, MemberRole.admin)  # Staff here, Admin of Bluebay: held to it
    assert [requires_two_step(db, policy, u) for u in (owner, staff)] == [False, True]


def test_a_required_owner_sets_two_step_up_before_getting_a_session(app, db, owner):
    _require_two_step(db)
    assert login(TestClient(app), owner.email).json() == {"status": "two_step_setup_required"}


def test_switching_the_rule_on_signs_out_owners_without_it_at_their_next_refresh(app, db, owner):
    desk = TestClient(app)
    assert login(desk, owner.email).json()["status"] == "signed_in"
    _require_two_step(db)
    resp = desk.post("/auth/refresh", headers=csrf_headers(desk))
    assert resp.status_code == 401 and "Sign in again to set it up" in resp.json()["detail"]


def test_my_account_tells_an_owner_it_is_required_and_keeps_it_on(owner_client, db, owner):
    secret = enrol_two_step(db, owner)
    _require_two_step(db)
    body = {"current_password": DEFAULT_PASSWORD, "code": totp_code(secret)}
    assert owner_client.post("/auth/two-step/disable", json=body, headers=H).status_code == 403
    assert owner_client.get("/auth/two-step").json()["required"] is True


def test_switching_the_rule_on_signs_out_admins_without_it_at_their_next_refresh(app, db, admin):
    desk = TestClient(app)
    login(desk, admin.email)
    _require_two_step(db)
    resp = desk.post("/auth/refresh", headers=csrf_headers(desk))
    assert resp.status_code == 401 and "Sign in again to set it up" in resp.json()["detail"]
    db.expire_all()
    assert db.query(UserSession).filter_by(user_id=admin.id).count() == 0


def test_refresh_keeps_working_for_admins_who_have_it(app, db, admin):
    secret = enrol_two_step(db, admin)
    desk = TestClient(app)
    login(desk, admin.email)
    _verify(desk, totp_code(secret))
    _require_two_step(db)
    assert desk.post("/auth/refresh", headers=csrf_headers(desk)).status_code == 200


def test_requiring_it_is_refused_until_the_super_admin_has_it_on(super_admin_client, db, super_admin):
    from tests.test_system import POLICY

    body = {**POLICY, "require_two_step_for_admins": True}
    refused = super_admin_client.put("/api/system/security-policy", json=body, headers=H)
    assert refused.status_code == 409 and "before requiring it" in refused.json()["detail"]
    enrol_two_step(db, super_admin)
    assert super_admin_client.put("/api/system/security-policy", json=body, headers=H).status_code == 200


def test_wrong_password_with_two_step_is_still_just_a_wrong_password(app, db, admin):
    enrol_two_step(db, admin)
    resp = login(TestClient(app), admin.email, "Wrong!Password99")
    assert resp.status_code == 401 and resp.json()["detail"] == "Invalid email or password"
    assert login(TestClient(app), admin.email, DEFAULT_PASSWORD).json()["status"] == "two_step_required"


def test_a_set_up_left_waiting_cannot_replace_an_authenticator_turned_on_meanwhile(app, db, admin):
    """Review fix: a password-only sign-in held a set-up challenge while the real user turned two-step on from
    My account; the old challenge could then swap in the attacker's authenticator and sign in."""
    from backend.models import UserFactor
    from tests.conftest import authenticate

    _require_two_step(db)
    attacker = TestClient(app)
    assert login(attacker, admin.email).json()["status"] == "two_step_setup_required"
    owner = authenticate(TestClient(app), admin)
    secret = owner.post("/auth/two-step/setup", json={"current_password": DEFAULT_PASSWORD}, headers=H).json()["secret"]
    assert owner.post("/auth/two-step/enable", json={"code": totp_code(secret)}, headers=H).status_code == 200
    assert attacker.post("/auth/login/enrol/start", headers=csrf_headers(attacker)).status_code == 410
    assert attacker.post("/auth/login/enrol/confirm", json={"code": "123456"},
                         headers=csrf_headers(attacker)).status_code == 410
    db.expire_all()
    factor = db.query(UserFactor).filter_by(user_id=admin.id).one()
    assert factor.confirmed_at is not None


def test_set_up_never_replaces_a_confirmed_authenticator(db, admin):
    import pytest

    from backend.services import two_step

    enrol_two_step(db, admin)
    with pytest.raises(two_step.AlreadyEnrolled):
        two_step.begin_enrolment(db, admin)


def test_a_password_change_cancels_a_sign_in_waiting_for_its_code(app, db, admin):
    secret = enrol_two_step(db, admin)
    waiting = TestClient(app)
    login(waiting, admin.email)
    from backend.services import session_service

    session_service.revoke_all_sessions(db, admin)
    db.commit()
    assert _verify(waiting, totp_code(secret)).status_code == 410
