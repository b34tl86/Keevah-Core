"""Invites: an emailed link with which a new person chooses their own password.

The link works once, for 72 hours; only a keyed digest of its token is stored. An admin setting the password,
a completed password reset, an email change or switching them off cancels it, and it never works for a deactivated
account.
"""
import logging
import re
from datetime import timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from backend.config import settings
from backend.database import utcnow
from backend.models import (
    AuditEvent,
    Membership,
    User,
    UserRole,
    UserSession,
    VerificationCode,
)
from backend.services import email_service, verification_codes
from backend.services.auth_service import verify_password
from backend.services.security_policy import require_strong_password
from tests.conftest import (
    authenticate,
    code_in,
    csrf_headers,
    login,
    make_tenant,
    make_user,
)

H = {"X-CSRF-Token": "test-csrf-token"}
BASE = "https://app.keevah.test"
NEW_PASSWORD = "Fresh!Passw0rd-26"
EXPIRED = "This link has expired or was already used."
UNAVAILABLE = ("Email invites aren't available: set up the email server and the public address, "
               "or set a password instead.")
ALREADY_SET = "This person has already set their password."
INVITEE = {"email": "new@test.com", "full_name": "New Person", "role": "viewer", "invite": True}


@pytest.fixture
def invites_on(mail_server, monkeypatch):
    """An email server and a public address: invites are available. Returns the outbox."""
    monkeypatch.setattr(settings, "public_base_url", BASE)
    return mail_server


def _token(mail: dict) -> str:
    return re.search(r"#token=([A-Za-z0-9_.\-]+)", mail["text"]).group(1)


def _invite(client, **overrides):
    return client.post("/api/users", json={**INVITEE, **overrides}, headers=H)


def _resend(client, user_id):
    return client.post(f"/api/users/{user_id}/invite", headers=H)


def _accept(client, token, password=NEW_PASSWORD):
    return client.post("/auth/invite/accept", json={"token": token, "password": password},
                       headers=csrf_headers(client))


def _later(monkeypatch, delta: timedelta) -> None:
    """Move the links' clock forward."""
    moved = utcnow() + delta
    monkeypatch.setattr(verification_codes, "utcnow", lambda: moved)


def _invitee(db) -> User:
    db.expire_all()
    return db.query(User).filter_by(email=INVITEE["email"]).one()


def _refused(resp) -> bool:
    return resp.status_code == 400 and resp.json()["detail"] == EXPIRED


def test_invite_creates_pending_user_and_emails_link(app, admin_client, invites_on, db, tenant, caplog):
    caplog.set_level(logging.DEBUG)
    resp = _invite(admin_client)
    assert resp.status_code == 201
    body = resp.json()
    assert body["invite_status"] == "pending" and body["tenant_id"] == tenant.id and body["role"] == "viewer"
    assert [m["to"] for m in invites_on] == ["new@test.com"]
    assert f"{BASE}/set-password#token=" in invites_on[0]["text"]
    token = _token(invites_on[0])
    user_id, _, secret = token.partition(".")
    assert user_id == str(body["id"]) and len(secret) >= 43

    db.expire_all()
    row = db.query(VerificationCode).filter_by(user_id=body["id"], purpose="invite").one()
    assert row.code_hash != token and secret not in row.code_hash and len(row.code_hash) == 64
    assert row.expires_at - row.created_at == timedelta(hours=72)
    user = _invitee(db)
    assert user.invite_sent_at is not None and user.invite_failed is False
    # No password anyone knows: signing in is refused like any wrong password, never an error.
    assert user.hashed_password.startswith("$2")
    assert login(TestClient(app), "new@test.com", NEW_PASSWORD).status_code == 401

    invited = db.query(AuditEvent).filter(AuditEvent.action == "user.invited").all()
    assert len(invited) == 1 and invited[0].target_id == str(body["id"]) and invited[0].tenant_id == tenant.id
    assert all(secret not in str(e.details) for e in db.query(AuditEvent))
    assert secret not in caplog.text
    listed = {u["email"]: u["invite_status"] for u in admin_client.get("/api/users").json()}
    assert listed == {"admin@test.com": None, "new@test.com": "pending"}


def test_invite_single_use(admin_client, client, invites_on, db):
    _invite(admin_client)
    token = _token(invites_on[0])
    assert _accept(client, token).status_code == 204
    assert _refused(_accept(client, token, "An0ther!Passw0rd-1"))
    assert verify_password(NEW_PASSWORD, _invitee(db).hashed_password)


def test_invite_expires_after_72_hours(admin_client, client, invites_on, db, monkeypatch):
    _invite(admin_client)
    token = _token(invites_on[0])
    _later(monkeypatch, timedelta(hours=71, minutes=59))
    assert _accept(client, token, "short").status_code == 422  # still a live link: only the password is refused
    _later(monkeypatch, timedelta(hours=72, minutes=1))
    assert _refused(_accept(client, token))
    assert not verify_password(NEW_PASSWORD, _invitee(db).hashed_password)


def test_invite_503_without_email_server_or_public_url(admin_client, mail_server, db, monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "")
    no_address = _invite(admin_client)
    assert no_address.status_code == 503 and no_address.json()["detail"] == UNAVAILABLE

    monkeypatch.setattr(settings, "public_base_url", BASE)
    pending = _invite(admin_client, email="pending@test.com").json()
    monkeypatch.setattr(settings, "smtp_host", None)
    no_server = _invite(admin_client)
    assert no_server.status_code == 503 and no_server.json()["detail"] == UNAVAILABLE
    resend = _resend(admin_client, pending["id"])
    assert resend.status_code == 503 and resend.json()["detail"] == UNAVAILABLE

    db.expire_all()
    assert db.query(User).filter_by(email="new@test.com").count() == 0
    assert [m["to"] for m in mail_server] == ["pending@test.com"]
    # Setting a password is still offered.
    with_password = {**INVITEE, "invite": False, "password": "N3w!UserPassw0rd"}
    assert admin_client.post("/api/users", json=with_password, headers=H).status_code == 201


def test_admin_cannot_invite_super_admin(admin_client, invites_on, db):
    resp = _invite(admin_client, role="super_admin")
    assert resp.status_code == 403
    assert invites_on == []
    db.expire_all()
    assert db.query(User).filter_by(email="new@test.com").count() == 0


def test_invite_scoped_to_own_organisation(admin_client, viewer_client, super_admin_client, invites_on, db, tenant):
    other = make_tenant(db, "Other", "other")
    assert _invite(admin_client, tenant_id=other.id).status_code == 403
    assert viewer_client.post("/api/users", json=INVITEE, headers=H).status_code == 403

    own = _invite(admin_client)  # an admin's invite always lands in their own organisation
    assert own.status_code == 201 and own.json()["tenant_id"] == tenant.id
    # A super admin names the organisation for an organisation role.
    assert _invite(super_admin_client, email="nowhere@other.com").status_code == 422
    outsider = _invite(super_admin_client, email="out@other.com", tenant_id=other.id)
    assert outsider.status_code == 201 and outsider.json()["tenant_id"] == other.id

    assert _resend(admin_client, outsider.json()["id"]).status_code == 404
    assert _resend(viewer_client, own.json()["id"]).status_code == 403
    assert [m["to"] for m in invites_on] == ["new@test.com", "out@other.com"]


def test_accept_weak_password_keeps_link_usable(admin_client, client, invites_on, db):
    _invite(admin_client)
    token = _token(invites_on[0])
    weak = _accept(client, token, "short")
    with pytest.raises(HTTPException) as rule:
        require_strong_password(db, "short", "password")
    assert weak.status_code == 422 and weak.json()["detail"] == rule.value.detail
    assert weak.json()["detail"][0]["loc"] == ["body", "password"]
    assert _invitee(db).invite_sent_at is not None
    assert _accept(client, token).status_code == 204


def test_accept_sets_password_revokes_sessions_and_audits(app, admin_client, client, invites_on, db, tenant):
    created = _invite(admin_client).json()
    token = _token(invites_on[0])
    stale = authenticate(TestClient(app), _invitee(db))
    assert stale.get("/auth/me").status_code == 401  # invited, not yet joined: nowhere to be signed in to

    assert _accept(client, token).status_code == 204
    assert stale.get("/auth/me").status_code == 401  # joined now, but that session was revoked
    assert db.query(UserSession).filter_by(user_id=created["id"]).count() == 0
    assert login(TestClient(app), "new@test.com", NEW_PASSWORD).json()["status"] == "signed_in"

    user = _invitee(db)
    assert user.invite_sent_at is None and user.invite_failed is False
    assert admin_client.get(f"/api/users/{created['id']}").json()["invite_status"] is None
    assert db.query(VerificationCode).filter_by(user_id=created["id"]).count() == 0
    accepted = db.query(AuditEvent).filter(AuditEvent.action == "user.invite_accepted").all()
    assert len(accepted) == 1
    assert accepted[0].target_id == str(created["id"]) and accepted[0].tenant_id == tenant.id
    assert accepted[0].actor_id == created["id"]
    secret = token.partition(".")[2]
    assert all(secret not in str(e.details) and NEW_PASSWORD not in str(e.details) for e in db.query(AuditEvent))

    resend = _resend(admin_client, created["id"])
    assert resend.status_code == 409 and resend.json()["detail"] == ALREADY_SET


def test_resend_respects_cooldown(admin_client, client, invites_on, db, monkeypatch):
    created = _invite(admin_client).json()
    first = _token(invites_on[0])
    assert _resend(admin_client, created["id"]).status_code == 429
    assert len(invites_on) == 1

    _later(monkeypatch, timedelta(seconds=61))
    resent = _resend(admin_client, created["id"])
    assert resent.status_code == 202 and resent.json()["invite_status"] == "pending"
    assert [m["to"] for m in invites_on] == ["new@test.com", "new@test.com"]
    second = _token(invites_on[1])
    assert second != first
    assert _refused(_accept(client, first))  # one live link per person: the earlier one stops working
    assert _accept(client, second).status_code == 204
    db.expire_all()
    assert db.query(AuditEvent).filter(AuditEvent.action == "user.invite_resent").count() == 1


def test_invite_cancelled_by_email_change(admin_client, client, invites_on, db):
    created = _invite(admin_client).json()
    token = _token(invites_on[0])
    moved = admin_client.put(f"/api/users/{created['id']}", json={"email": "moved@test.com"}, headers=H)
    assert moved.status_code == 200 and moved.json()["invite_status"] == "failed"  # ready to send again

    assert _refused(_accept(client, token))
    db.expire_all()
    user = db.get(User, created["id"])
    assert not verify_password(NEW_PASSWORD, user.hashed_password)
    assert user.invite_sent_at is None


def test_email_change_leaves_the_invite_ready_to_resend_to_the_new_address(admin_client, client, invites_on, db,
                                                                           viewer):
    created = _invite(admin_client).json()
    old = _token(invites_on[0])
    moved = admin_client.put(f"/api/users/{created['id']}", json={"email": "moved@test.com"}, headers=H)
    assert moved.json()["invite_status"] == "failed"

    resent = _resend(admin_client, created["id"])  # no wait: the old link is already gone
    assert resent.status_code == 202 and resent.json()["invite_status"] == "pending"
    invites = [m for m in invites_on if "#token=" in m["text"]]
    assert [m["to"] for m in invites] == ["new@test.com", "moved@test.com"]
    assert _refused(_accept(client, old))
    assert _accept(client, _token(invites[-1])).status_code == 204

    # Someone who was never invited isn't marked as needing one when their address changes.
    plain = admin_client.put(f"/api/users/{viewer.id}", json={"email": "renamed@test.com"}, headers=H)
    assert plain.status_code == 200 and plain.json()["invite_status"] is None
    # An admin setting the password still ends the invite.
    admin_client.put(f"/api/users/{created['id']}", json={"password": "Br4nd!NewPassw0rd"}, headers=H)
    assert admin_client.get(f"/api/users/{created['id']}").json()["invite_status"] is None


def test_failed_invite_email_change_still_resendable(admin_client, client, invites_on, db, monkeypatch):
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *args, **kwargs: (False, "Connection refused"))
    created = _invite(admin_client).json()
    assert admin_client.get(f"/api/users/{created['id']}").json()["invite_status"] == "failed"
    moved = admin_client.put(f"/api/users/{created['id']}", json={"email": "moved@test.com"}, headers=H)
    assert moved.json()["invite_status"] == "failed"
    assert _resend(admin_client, created["id"]).status_code == 202


def test_invite_events_show_in_the_persons_recent_activity(app, admin_client, client, invites_on, monkeypatch):
    server_up = {"ok": False}

    def flaky_send(config, to_email, subject, text_content, html_content, timeout=12):
        if not server_up["ok"]:
            return False, "Connection refused"
        invites_on.append({"to": to_email, "subject": subject, "text": text_content})
        return True, "sent"

    monkeypatch.setattr(email_service, "_sync_send_email", flaky_send)
    created = _invite(admin_client).json()
    server_up["ok"] = True
    _resend(admin_client, created["id"])
    assert _accept(client, _token(invites_on[-1])).status_code == 204

    person = TestClient(app)
    assert login(person, "new@test.com", NEW_PASSWORD).json()["status"] == "signed_in"
    summaries = [e["summary"] for e in person.get("/auth/activity").json()]
    assert summaries[1:5] == [
        "Password set from your invite",
        "An administrator sent your invite again",
        "Your invite email couldn't be sent",
        "An administrator invited you",
    ]


def test_invite_refused_for_inactive_user(admin_client, client, invites_on, db, tenant):
    created = _invite(admin_client).json()
    token = _token(invites_on[0])
    off = admin_client.put(f"/api/users/{created['id']}", json={"is_active": False}, headers=H)
    assert off.status_code == 200
    assert _refused(_accept(client, token))
    assert not verify_password(NEW_PASSWORD, _invitee(db).hashed_password)

    # Nor while their organisation is switched off.
    admin_client.put(f"/api/users/{created['id']}", json={"is_active": True}, headers=H)
    db.refresh(tenant)
    tenant.is_active = False
    db.commit()
    assert _refused(_accept(client, token))
    assert not verify_password(NEW_PASSWORD, _invitee(db).hashed_password)


def test_an_invite_for_a_switched_off_organisation_is_refused(admin_client, client, invites_on, db, tenant):
    _invite(admin_client)
    tenant.is_active = False
    db.commit()
    assert _refused(_accept(client, _token(invites_on[-1])))
    assert not verify_password(NEW_PASSWORD, _invitee(db).hashed_password)
    # Refused, not spent: switched back on within its 72 hours, the same link works.
    tenant.is_active = True
    db.commit()
    assert _accept(client, _token(invites_on[-1])).status_code == 204


def _pending(db) -> Membership:
    return db.scalars(select(Membership).where(Membership.user_id == _invitee(db).id)).one()


def test_an_invite_whose_membership_is_switched_off_is_refused(admin_client, client, invites_on, db):
    _invite(admin_client)
    _pending(db).is_active = False  # switched off in the organisation, as the Members page will do it
    db.commit()
    assert _refused(_accept(client, _token(invites_on[-1])))
    assert not verify_password(NEW_PASSWORD, _invitee(db).hashed_password)


def test_a_link_only_joins_the_organisation_it_names(admin_client, client, invites_on, db):
    _invite(admin_client)
    elsewhere = make_tenant(db, "Bluebay Clinic", "bluebay")
    db.execute(update(VerificationCode).where(VerificationCode.purpose == "invite").values(target=str(elsewhere.id)))
    db.commit()
    assert _refused(_accept(client, _token(invites_on[-1])))  # no invite of theirs is waiting there
    assert _pending(db).accepted_at is None


def test_an_invited_operator_still_accepts(super_admin_client, client, invites_on, db):
    resp = super_admin_client.post("/api/users", json={**INVITEE, "role": "super_admin"}, headers=H)
    assert resp.status_code == 201
    assert _accept(client, _token(invites_on[-1])).status_code == 204  # an operator's link names no organisation
    assert verify_password(NEW_PASSWORD, _invitee(db).hashed_password)


def _invite_mails(outbox: list) -> list:
    return [m for m in outbox if "#token=" in m["text"]]


def test_deactivating_cancels_invite(admin_client, client, invites_on, db):
    created = _invite(admin_client).json()
    token = _token(invites_on[0])
    assert admin_client.put(f"/api/users/{created['id']}", json={"is_active": False}, headers=H).status_code == 200
    # Switched on again well within the link's 72 hours: the link emailed before stays dead.
    on = admin_client.put(f"/api/users/{created['id']}", json={"is_active": True}, headers=H)
    assert on.status_code == 200
    assert _refused(_accept(client, token))
    assert not verify_password(NEW_PASSWORD, _invitee(db).hashed_password)
    assert on.json()["invite_status"] == "failed"  # shown as needing a new invite
    assert db.query(VerificationCode).filter_by(user_id=created["id"], purpose="invite").count() == 0

    # A new invite works (no wait: the old link is already gone).
    assert _resend(admin_client, created["id"]).status_code == 202
    assert _accept(client, _token(_invite_mails(invites_on)[-1])).status_code == 204

    # Switching someone off with Deactivate (DELETE) cancels theirs too.
    other = _invite(admin_client, email="other@test.com").json()
    other_token = _token(_invite_mails(invites_on)[-1])
    assert admin_client.delete(f"/api/users/{other['id']}", headers=H).status_code == 204
    admin_client.put(f"/api/users/{other['id']}", json={"is_active": True}, headers=H)
    assert _refused(_accept(client, other_token))
    assert admin_client.get(f"/api/users/{other['id']}").json()["invite_status"] == "failed"

    # Someone who was never invited isn't marked as needing an invite when switched off and on.
    plain = make_user(db, "plain@test.com", UserRole.viewer, tenant=_invitee(db).tenant)
    admin_client.put(f"/api/users/{plain.id}", json={"is_active": False}, headers=H)
    back = admin_client.put(f"/api/users/{plain.id}", json={"is_active": True}, headers=H)
    assert back.json()["invite_status"] is None


def test_resend_refused_for_inactive_user(admin_client, invites_on, db, monkeypatch):
    created = _invite(admin_client).json()
    admin_client.put(f"/api/users/{created['id']}", json={"is_active": False}, headers=H)
    _later(monkeypatch, timedelta(seconds=61))  # past the resend cooldown

    resp = _resend(admin_client, created["id"])
    assert resp.status_code == 409 and resp.json()["detail"] == "This person is switched off."
    assert len(_invite_mails(invites_on)) == 1
    assert db.query(VerificationCode).filter_by(user_id=created["id"], purpose="invite").count() == 0


def test_admin_set_password_cancels_invite(app, admin_client, client, invites_on, db):
    created = _invite(admin_client).json()
    token = _token(invites_on[0])
    set_by_admin = admin_client.put(f"/api/users/{created['id']}", json={"password": "Br4nd!NewPassw0rd"},
                                    headers=H)
    assert set_by_admin.status_code == 200 and set_by_admin.json()["invite_status"] is None

    assert _refused(_accept(client, token))
    user = _invitee(db)
    assert verify_password("Br4nd!NewPassw0rd", user.hashed_password)
    assert not verify_password(NEW_PASSWORD, user.hashed_password)
    assert db.query(VerificationCode).filter_by(user_id=created["id"], purpose="invite").count() == 0


def test_password_reset_cancels_invite(admin_client, client, invites_on, db):
    created = _invite(admin_client).json()
    token = _token(invites_on[0])
    asked = client.post("/auth/password-reset/request", json={"email": "new@test.com"}, headers=csrf_headers(client))
    assert asked.status_code == 202
    confirmed = client.post("/auth/password-reset/confirm",
                            json={"email": "new@test.com", "code": code_in(invites_on[-1]),
                                  "new_password": "Reset!Passw0rd-26"},
                            headers=csrf_headers(client))
    assert confirmed.status_code == 200

    assert _refused(_accept(client, token))
    assert verify_password("Reset!Passw0rd-26", _invitee(db).hashed_password)
    assert admin_client.get(f"/api/users/{created['id']}").json()["invite_status"] is None


def test_options_reports_invites(client, mail_server, monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "")
    assert client.get("/auth/options").json().items() >= {"password_reset": True, "invites": False}.items()
    monkeypatch.setattr(settings, "public_base_url", BASE)
    assert client.get("/auth/options").json().items() >= {"password_reset": True, "invites": True}.items()
    monkeypatch.setattr(settings, "smtp_host", None)
    assert client.get("/auth/options").json().items() >= {"password_reset": False, "invites": False}.items()


def test_failed_invite_email_audited_and_marked_failed(admin_client, client, invites_on, db, monkeypatch):
    server_up = {"ok": False}

    def flaky_send(config, to_email, subject, text_content, html_content, timeout=12):
        if not server_up["ok"]:
            return False, "Connection refused"
        invites_on.append({"to": to_email, "subject": subject, "text": text_content})
        return True, "sent"

    monkeypatch.setattr(email_service, "_sync_send_email", flaky_send)
    created = _invite(admin_client)
    assert created.status_code == 201
    user_id = created.json()["id"]
    assert admin_client.get(f"/api/users/{user_id}").json()["invite_status"] == "failed"
    db.expire_all()
    failed = db.query(AuditEvent).filter(AuditEvent.action == "user.invite_failed").all()
    assert len(failed) == 1 and failed[0].outcome == "failure" and failed[0].target_id == str(user_id)

    server_up["ok"] = True
    assert _resend(admin_client, user_id).status_code == 202  # no wait: the failed link was never delivered
    assert admin_client.get(f"/api/users/{user_id}").json()["invite_status"] == "pending"
    assert [m["to"] for m in invites_on] == ["new@test.com"]
    assert _accept(client, _token(invites_on[0])).status_code == 204


def test_tampered_or_malformed_tokens_are_refused(admin_client, client, invites_on, db, tenant):
    _invite(admin_client)
    token = _token(invites_on[0])
    user_id, _, secret = token.partition(".")
    someone_else = make_user(db, "else@test.com", UserRole.viewer, tenant)
    flipped = secret[:-1] + ("A" if secret[-1] != "A" else "B")
    for bad in (f"{user_id}.{flipped}", f"{someone_else.id}.{secret}", secret, f"{user_id}.", ".",
                f"١.{secret}", f"{user_id}{secret}"):
        assert _refused(_accept(client, bad)), bad
    assert _accept(client, token).status_code == 204  # wrong guesses don't spend the real link


def test_a_password_or_an_invite_is_required(admin_client, invites_on):
    neither = admin_client.post("/api/users", json={**INVITEE, "invite": False}, headers=H)
    assert neither.status_code == 422 and neither.json()["detail"][0]["loc"] == ["body", "password"]
    both = _invite(admin_client, password="N3w!UserPassw0rd")
    assert both.status_code == 422 and both.json()["detail"][0]["loc"] == ["body", "password"]
    assert invites_on == []


def test_migrations_add_the_invite_columns_to_an_old_database(tmp_path):
    from sqlalchemy import create_engine, text

    from backend.database import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR)"))
        conn.execute(text("INSERT INTO users (id, email) VALUES (1, 'old@test.com')"))
    run_migrations(eng)
    run_migrations(eng)  # idempotent
    with eng.connect() as conn:
        row = conn.execute(text("SELECT invite_sent_at, invite_failed FROM users WHERE id = 1")).one()
    assert tuple(row) == (None, 0)  # existing people aren't invited


def test_two_accepts_of_one_link_at_the_same_moment_only_one_wins(tmp_path, monkeypatch):
    """Two sessions both find the live link before either spends it (a file database, so they are two real
    connections): exactly one sets the password, the other is told the link is spent."""
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker

    from backend.database import Base
    from backend.dependencies import get_db
    from backend.main import create_app
    from backend.routers import invites

    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}", connect_args={"timeout": 10})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with sessions() as setup:
        tenant = make_tenant(setup)
        user = make_user(setup, "new@test.com", UserRole.viewer, tenant)
        user.invite_sent_at, user.needs_password = utcnow(), True  # invited, as the Users page leaves them
        user.memberships[0].accepted_at, user.memberships[0].invite_sent_at = None, user.invite_sent_at
        token = verification_codes.issue_link(setup, user, verification_codes.INVITE, timedelta(hours=72),
                                              target=str(tenant.id))
        setup.commit()
        user_id = user.id

    def get_session():
        with sessions() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = get_session
    first, second = TestClient(app), TestClient(app)
    real_verify, replies = invites.verification_codes.verify_link, {}

    def verify_then_let_the_other_accept(db, tok, purpose):
        found = real_verify(db, tok, purpose)
        if "begun" not in replies:  # the first request has the live link in hand; the second now runs in full
            replies["begun"] = True
            replies["second"] = _accept(second, tok, "Second!Passw0rd-22")
        return found

    monkeypatch.setattr(invites.verification_codes, "verify_link", verify_then_let_the_other_accept)

    replies["first"] = _accept(first, token, "First!Passw0rd-11")

    outcomes = [replies["first"], replies["second"]]
    assert sorted(r.status_code for r in outcomes) == [204, 400]
    assert next(r for r in outcomes if r.status_code == 400).json()["detail"] == EXPIRED
    winner = "First!Passw0rd-11" if replies["first"].status_code == 204 else "Second!Passw0rd-22"
    with sessions() as check:
        assert verify_password(winner, check.get(User, user_id).hashed_password)
        accepted = check.scalars(select(AuditEvent).where(AuditEvent.action == "user.invite_accepted")).all()
        assert len(accepted) == 1  # one acceptance in the record, not two


def test_a_token_with_leading_zeros_in_the_person_number_is_refused(admin_client, client, invites_on, db):
    _invite(admin_client)
    token = _token(invites_on[0])
    user_id, _, secret = token.partition(".")

    for padded in (f"0{user_id}.{secret}", f"000{user_id}.{secret}"):
        assert _refused(_accept(client, padded)), padded
    assert _accept(client, token).status_code == 204  # the token as emailed still works


def test_the_invited_password_is_hashed_before_the_link_is_spent(admin_client, client, invites_on, monkeypatch):
    from backend.routers import invites

    order = []
    real_hash, real_spend = invites.hash_password, verification_codes.spend
    monkeypatch.setattr(invites, "hash_password", lambda p: order.append("hash") or real_hash(p))
    monkeypatch.setattr(verification_codes, "spend", lambda db, row: order.append("spend") or real_spend(db, row))
    _invite(admin_client)
    order.clear()  # the invite itself hashed an unusable password

    assert _accept(client, _token(invites_on[0])).status_code == 204

    assert order == ["hash", "spend"]
