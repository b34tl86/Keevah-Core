"""Per-account sign-in lockout: the per-address limit alone doesn't stop an attacker using many addresses."""
from datetime import timedelta

import pytest

from backend.database import utcnow
from backend.models import AuditEvent
from backend.services.security_policy import SecurityPolicy, get_policy
from tests.conftest import login

WRONG = "Wrong!Password1"


@pytest.fixture(autouse=True)
def _no_per_address_limit(monkeypatch):
    # Isolate the per-account lockout from the 5/minute per-address sign-in limit.
    from backend.middleware.rate_limit import limiter

    monkeypatch.setattr(limiter, "enabled", False)


def _fail(client, email, times):
    for _ in range(times):
        assert login(client, email, WRONG).status_code == 401


def test_account_locks_after_repeated_failures_even_with_the_right_password(client, db, admin):
    _fail(client, admin.email, get_policy(db).lockout_threshold)
    resp = login(client, admin.email)
    assert resp.status_code == 429
    assert "Too many failed sign-in attempts" in resp.json()["detail"]
    assert int(resp.headers["Retry-After"]) > 0


def test_unknown_accounts_lock_the_same_way(client, db):
    # Otherwise the different response would reveal which emails exist.
    _fail(client, "nobody@example.com", get_policy(db).lockout_threshold)
    assert login(client, "nobody@example.com", WRONG).status_code == 429


def test_blocked_attempts_are_recorded_and_do_not_extend_the_lock(client, db, admin):
    _fail(client, admin.email, get_policy(db).lockout_threshold)
    login(client, admin.email)
    db.expire_all()
    actions = [e.action for e in db.query(AuditEvent).order_by(AuditEvent.id)]
    assert actions[-1] == "auth.login_blocked"
    assert actions.count("auth.login_failed") == get_policy(db).lockout_threshold


def test_lock_lifts_once_the_failures_are_older_than_the_window(client, db, admin):
    policy = get_policy(db)
    _fail(client, admin.email, policy.lockout_threshold)
    old = utcnow() - timedelta(minutes=policy.lockout_minutes + 1)
    db.query(AuditEvent).filter(AuditEvent.action == "auth.login_failed").update(
        {"created_at": old}, synchronize_session=False)  # bypasses the ORM guard on purpose: test setup
    db.commit()
    assert login(client, admin.email).status_code == 200


def test_a_successful_sign_in_resets_the_count(client, db, admin):
    threshold = get_policy(db).lockout_threshold
    _fail(client, admin.email, threshold - 1)
    assert login(client, admin.email).status_code == 200
    _fail(client, admin.email, threshold - 1)
    assert login(client, admin.email).status_code == 200


def test_other_accounts_are_not_affected(client, db, admin, viewer):
    _fail(client, admin.email, get_policy(db).lockout_threshold)
    assert login(client, viewer.email).status_code == 200


def test_policy_defaults_are_sensible(db):
    assert get_policy(db) == SecurityPolicy(lockout_threshold=10, lockout_minutes=15)
