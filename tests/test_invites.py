"""Invites: an emailed link with which someone joins an organisation (a new person also chooses a password).

The link works once, for 72 hours; only a keyed digest of its token is stored. Each organisation's link is its own.
An admin setting the password, an email change or switching them off cancels it, and it never works for a
deactivated account. Invites are sent from the members API (/api/tenants/{id}/members).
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
    MemberRole,
    Membership,
    User,
    UserRole,
    UserSession,
    VerificationCode,
)
from backend.services import email_service, verification_codes
from backend.services.auth_service import verify_password
from backend.services.memberships import PASSWORD_NOT_NEEDED, withdraw_invites
from backend.services.security_policy import require_strong_password
from tests.conftest import (
    add_membership,
    authenticate,
    code_in,
    csrf_headers,
    login,
    make_member,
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
INVITEE = {"email": "new@test.com", "full_name": "New Person", "role": "staff", "invite": True}
ALREADY_JOINED = "This person has already joined."


def _tid(client) -> int:
    return client.get("/auth/me").json()["active"]["tenant_id"]


def _members(client, tenant_id=None) -> str:
    return f"/api/tenants/{tenant_id or _tid(client)}/members"




def _token(mail: dict) -> str:
    return re.search(r"#token=([A-Za-z0-9_.\-]+)", mail["text"]).group(1)


def _invite(client, tenant_id=None, **overrides):
    return client.post(_members(client, tenant_id), json={**INVITEE, **overrides}, headers=H)


def _resend(client, user_id, tenant_id=None):
    return client.post(f"{_members(client, tenant_id)}/{user_id}/invite", headers=H)


def _member(client, user_id) -> dict:
    return client.get(f"{_members(client)}/{user_id}").json()


def _put(client, user_id, **changes):
    return client.put(f"{_members(client)}/{user_id}", json=changes, headers=H)


def _account(client, user_id, **changes):
    return client.put(f"{_members(client)}/{user_id}/account", json=changes, headers=H)


def _accept(client, token, password=NEW_PASSWORD):
    body = {"token": token} if password is None else {"token": token, "password": password}
    return client.post("/auth/invite/accept", json=body, headers=csrf_headers(client))


def _later(monkeypatch, delta: timedelta) -> None:
    """Move the links' clock forward."""
    moved = utcnow() + delta
    monkeypatch.setattr(verification_codes, "utcnow", lambda: moved)


def _invitee(db) -> User:
    db.expire_all()
    return db.query(User).filter_by(email=INVITEE["email"]).one()


def _refused(resp) -> bool:
    return resp.status_code == 400 and resp.json()["detail"] == EXPIRED


def _pending(db, email=INVITEE["email"]) -> Membership:
    db.expire_all()
    user = db.query(User).filter_by(email=email).one()
    return db.scalars(select(Membership).where(Membership.user_id == user.id)).one()


def test_invite_creates_pending_user_and_emails_link(app, admin_client, invites_on, db, tenant, caplog):
    caplog.set_level(logging.DEBUG)
    resp = _invite(admin_client)
    assert resp.status_code == 201
    body = resp.json()
    assert body["invite_status"] == "pending" and body["tenant_id"] == tenant.id and body["role"] == "staff"
    assert [m["to"] for m in invites_on] == ["new@test.com"]
    assert f"{BASE}/set-password#token=" in invites_on[0]["text"]
    token = _token(invites_on[0])
    user_id, _, secret = token.partition(".")
    assert user_id == str(body["user_id"]) and len(secret) >= 43

    db.expire_all()
    row = db.query(VerificationCode).filter_by(user_id=body["user_id"], purpose="invite").one()
    assert row.code_hash != token and secret not in row.code_hash and len(row.code_hash) == 64
    assert row.expires_at - row.created_at == timedelta(hours=72)
    user = _invitee(db)
    assert _pending(db).invite_sent_at is not None and _pending(db).invite_failed is False
    # No password anyone knows: signing in is refused like any wrong password, never an error.
    assert user.hashed_password.startswith("$2")
    assert login(TestClient(app), "new@test.com", NEW_PASSWORD).status_code == 401

    invited = db.query(AuditEvent).filter(AuditEvent.action == "user.invited").all()
    assert len(invited) == 1 and invited[0].target_id == str(body["user_id"]) and invited[0].tenant_id == tenant.id
    assert all(secret not in str(e.details) for e in db.query(AuditEvent))
    assert secret not in caplog.text
    listed = {u["email"]: u["invite_status"] for u in admin_client.get(_members(admin_client)).json()}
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
    resend = _resend(admin_client, pending["user_id"])
    assert resend.status_code == 503 and resend.json()["detail"] == UNAVAILABLE

    db.expire_all()
    assert db.query(User).filter_by(email="new@test.com").count() == 0
    assert [m["to"] for m in mail_server] == ["pending@test.com"]
    # Setting a password is still offered.
    assert _invite(admin_client, invite=False, password="N3w!UserPassw0rd").status_code == 201


def test_admin_cannot_invite_an_owner_or_an_operator(admin_client, invites_on, db):
    assert _invite(admin_client, role="super_admin").status_code == 422  # not a role in an organisation
    resp = _invite(admin_client, role="owner")
    assert resp.status_code == 403
    assert invites_on == []
    db.expire_all()
    assert db.query(User).filter_by(email="new@test.com").count() == 0


def test_invite_scoped_to_own_organisation(admin_client, viewer_client, super_admin_client, invites_on, db, tenant):
    other = make_tenant(db, "Other", "other")
    assert _invite(admin_client, tenant_id=other.id).status_code == 404  # not their organisation: as if none
    assert _invite(viewer_client).status_code == 403

    own = _invite(admin_client)
    assert own.status_code == 201 and own.json()["tenant_id"] == tenant.id
    # A super admin names the organisation in the path.
    outsider = _invite(super_admin_client, email="out@other.com", tenant_id=other.id)
    assert outsider.status_code == 201 and outsider.json()["tenant_id"] == other.id

    assert _resend(admin_client, outsider.json()["user_id"]).status_code == 404
    assert _resend(viewer_client, own.json()["user_id"]).status_code == 403
    assert [m["to"] for m in invites_on] == ["new@test.com", "out@other.com"]


def test_accept_weak_password_keeps_link_usable(admin_client, client, invites_on, db):
    _invite(admin_client)
    token = _token(invites_on[0])
    weak = _accept(client, token, "short")
    with pytest.raises(HTTPException) as rule:
        require_strong_password(db, "short", "password")
    assert weak.status_code == 422 and weak.json()["detail"] == rule.value.detail
    assert weak.json()["detail"][0]["loc"] == ["body", "password"]
    assert _pending(db).invite_sent_at is not None
    assert _accept(client, token).status_code == 204


def test_accept_sets_password_revokes_sessions_and_audits(app, admin_client, client, invites_on, db, tenant):
    created = _invite(admin_client).json()
    token = _token(invites_on[0])
    stale = authenticate(TestClient(app), _invitee(db))
    assert stale.get("/auth/me").status_code == 401  # invited, not yet joined: nowhere to be signed in to

    assert _accept(client, token).status_code == 204
    assert stale.get("/auth/me").status_code == 401  # joined now, but that session was revoked
    assert db.query(UserSession).filter_by(user_id=created["user_id"]).count() == 0
    assert login(TestClient(app), "new@test.com", NEW_PASSWORD).json()["status"] == "signed_in"

    assert _pending(db).accepted_at is not None and _pending(db).invite_failed is False
    assert _member(admin_client, created["user_id"])["invite_status"] is None
    assert db.query(VerificationCode).filter_by(user_id=created["user_id"]).count() == 0
    accepted = db.query(AuditEvent).filter(AuditEvent.action == "user.invite_accepted").all()
    assert len(accepted) == 1
    assert accepted[0].target_id == str(created["user_id"]) and accepted[0].tenant_id == tenant.id
    assert accepted[0].actor_id == created["user_id"]
    secret = token.partition(".")[2]
    assert all(secret not in str(e.details) and NEW_PASSWORD not in str(e.details) for e in db.query(AuditEvent))

    resend = _resend(admin_client, created["user_id"])
    assert resend.status_code == 409 and resend.json()["detail"] == ALREADY_JOINED


def test_resend_respects_cooldown(admin_client, client, invites_on, db, monkeypatch):
    created = _invite(admin_client).json()
    first = _token(invites_on[0])
    assert _resend(admin_client, created["user_id"]).status_code == 429
    assert len(invites_on) == 1

    _later(monkeypatch, timedelta(seconds=61))
    resent = _resend(admin_client, created["user_id"])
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
    moved = _account(admin_client, created["user_id"], email="moved@test.com")
    assert moved.status_code == 200 and moved.json()["invite_status"] == "failed"  # ready to send again

    assert _refused(_accept(client, token))
    db.expire_all()
    user = db.get(User, created["user_id"])
    assert not verify_password(NEW_PASSWORD, user.hashed_password)


def test_email_change_leaves_the_invite_ready_to_resend_to_the_new_address(admin_client, client, invites_on, db,
                                                                           viewer):
    created = _invite(admin_client).json()
    old = _token(invites_on[0])
    moved = _account(admin_client, created["user_id"], email="moved@test.com")
    assert moved.json()["invite_status"] == "failed"

    resent = _resend(admin_client, created["user_id"])  # no wait: the old link is already gone
    assert resent.status_code == 202 and resent.json()["invite_status"] == "pending"
    invites = [m for m in invites_on if "#token=" in m["text"]]
    assert [m["to"] for m in invites] == ["new@test.com", "moved@test.com"]
    assert _refused(_accept(client, old))
    assert _accept(client, _token(invites[-1])).status_code == 204

    # Someone who was never invited isn't marked as needing one when their address changes.
    plain = _account(admin_client, viewer.id, email="renamed@test.com")
    assert plain.status_code == 200 and plain.json()["invite_status"] is None
    # An admin setting the password still ends the invite.
    _account(admin_client, created["user_id"], password="Br4nd!NewPassw0rd")
    assert _member(admin_client, created["user_id"])["invite_status"] is None


def test_failed_invite_email_change_still_resendable(admin_client, client, invites_on, db, monkeypatch):
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *args, **kwargs: (False, "Connection refused"))
    created = _invite(admin_client).json()
    assert _member(admin_client, created["user_id"])["invite_status"] == "failed"
    moved = _account(admin_client, created["user_id"], email="moved@test.com")
    assert moved.json()["invite_status"] == "failed"
    assert _resend(admin_client, created["user_id"]).status_code == 202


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
    _resend(admin_client, created["user_id"])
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
    off = _put(admin_client, created["user_id"], is_active=False)
    assert off.status_code == 200
    assert _refused(_accept(client, token))
    assert not verify_password(NEW_PASSWORD, _invitee(db).hashed_password)

    # Nor while their organisation is switched off.
    _put(admin_client, created["user_id"], is_active=True)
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


def test_an_invited_operator_still_accepts(client, db):
    """Operators are no longer invited, but a link sent to one before the upgrade (it names no organisation)
    still sets their password."""
    operator = make_user(db, INVITEE["email"], UserRole.super_admin)
    operator.needs_password = True
    token = verification_codes.issue_link(db, operator, verification_codes.INVITE, timedelta(hours=72))
    db.commit()
    assert _accept(client, token).status_code == 204
    assert verify_password(NEW_PASSWORD, _invitee(db).hashed_password)


def _invite_mails(outbox: list) -> list:
    return [m for m in outbox if "#token=" in m["text"]]


def test_deactivating_cancels_invite(admin_client, super_admin_client, client, invites_on, db, tenant):
    created = _invite(admin_client).json()
    token = _token(invites_on[0])
    assert _put(admin_client, created["user_id"], is_active=False).status_code == 200
    # Switched on again well within the link's 72 hours: the link emailed before stays dead.
    on = _put(admin_client, created["user_id"], is_active=True)
    assert on.status_code == 200
    assert _refused(_accept(client, token))
    assert not verify_password(NEW_PASSWORD, _invitee(db).hashed_password)
    assert on.json()["invite_status"] == "failed"  # shown as needing a new invite
    assert db.query(VerificationCode).filter_by(user_id=created["user_id"], purpose="invite").count() == 0

    # A new invite works (no wait: the old link is already gone).
    assert _resend(admin_client, created["user_id"]).status_code == 202
    assert _accept(client, _token(_invite_mails(invites_on)[-1])).status_code == 204

    # An operator switching the account off everywhere (DELETE /api/users) cancels theirs too.
    other = _invite(admin_client, email="other@test.com").json()
    other_token = _token(_invite_mails(invites_on)[-1])
    assert super_admin_client.delete(f"/api/users/{other['user_id']}", headers=H).status_code == 204
    super_admin_client.put(f"/api/users/{other['user_id']}", json={"is_active": True}, headers=H)
    assert _refused(_accept(client, other_token))
    assert _member(admin_client, other["user_id"])["invite_status"] == "failed"

    # Someone who was never invited isn't marked as needing an invite when switched off and on.
    plain = make_user(db, "plain@test.com", UserRole.viewer, tenant=tenant)
    _put(admin_client, plain.id, is_active=False)
    back = _put(admin_client, plain.id, is_active=True)
    assert back.json()["invite_status"] is None


def test_resend_refused_for_inactive_user(admin_client, invites_on, db, monkeypatch):
    created = _invite(admin_client).json()
    _put(admin_client, created["user_id"], is_active=False)
    _later(monkeypatch, timedelta(seconds=61))  # past the resend cooldown

    resp = _resend(admin_client, created["user_id"])
    assert resp.status_code == 409 and resp.json()["detail"] == "This person is switched off."
    assert len(_invite_mails(invites_on)) == 1
    assert db.query(VerificationCode).filter_by(user_id=created["user_id"], purpose="invite").count() == 0


def test_admin_set_password_cancels_invite(app, admin_client, client, invites_on, db):
    created = _invite(admin_client).json()
    token = _token(invites_on[0])
    set_by_admin = _account(admin_client, created["user_id"], password="Br4nd!NewPassw0rd")
    assert set_by_admin.status_code == 200 and set_by_admin.json()["invite_status"] is None

    assert _refused(_accept(client, token))
    user = _invitee(db)
    assert verify_password("Br4nd!NewPassw0rd", user.hashed_password)
    assert not verify_password(NEW_PASSWORD, user.hashed_password)
    assert db.query(VerificationCode).filter_by(user_id=created["user_id"], purpose="invite").count() == 0


def test_password_reset_clears_needs_password_and_leaves_invites_live(admin_client, client, invites_on, db):
    created = _invite(admin_client).json()
    token = _token(invites_on[0])
    asked = client.post("/auth/password-reset/request", json={"email": "new@test.com"}, headers=csrf_headers(client))
    assert asked.status_code == 202
    confirmed = client.post("/auth/password-reset/confirm",
                            json={"email": "new@test.com", "code": code_in(invites_on[-1]),
                                  "new_password": "Reset!Passw0rd-26"},
                            headers=csrf_headers(client))
    assert confirmed.status_code == 200

    assert _invitee(db).needs_password is False
    assert _member(admin_client, created["user_id"])["invite_status"] == "pending"
    assert _accept(client, token).status_code == 422  # it has a password now: the link just joins
    assert _accept(client, token, password=None).status_code == 204
    assert verify_password("Reset!Passw0rd-26", _invitee(db).hashed_password)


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
    user_id = created.json()["user_id"]
    assert _member(admin_client, user_id)["invite_status"] == "failed"
    db.expire_all()
    failed = db.query(AuditEvent).filter(AuditEvent.action == "user.invite_failed").all()
    assert len(failed) == 1 and failed[0].outcome == "failure" and failed[0].target_id == str(user_id)

    server_up["ok"] = True
    assert _resend(admin_client, user_id).status_code == 202  # no wait: the failed link was never delivered
    assert _member(admin_client, user_id)["invite_status"] == "pending"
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
    neither = _invite(admin_client, invite=False)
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
    from backend.services import memberships

    order = []
    real_hash, real_spend = memberships.hash_password, verification_codes.spend
    monkeypatch.setattr(memberships, "hash_password", lambda p: order.append("hash") or real_hash(p))
    monkeypatch.setattr(verification_codes, "spend", lambda db, row: order.append("spend") or real_spend(db, row))
    _invite(admin_client)
    order.clear()  # the invite itself hashed an unusable password

    assert _accept(client, _token(invites_on[0])).status_code == 204

    assert order == ["hash", "spend"]


# ------------------------------------------------------------------ invites are pending memberships

def _link_for(db, user, tenant, monkeypatch=None) -> str:
    """A pending membership of `tenant` for `user` (made if missing) and a live link for it, as invites.send leaves
    them (without the email)."""
    membership = db.scalars(select(Membership).where(Membership.user_id == user.id,
                                                     Membership.tenant_id == tenant.id)).first()
    if membership is None:
        membership = add_membership(db, user, tenant, MemberRole.staff, accepted=False)
    token = verification_codes.issue_link(db, user, verification_codes.INVITE, verification_codes.INVITE_TTL,
                                          target=str(tenant.id))
    membership.invite_sent_at = utcnow()
    db.commit()
    return token


@pytest.fixture
def ana(db, harbourline):
    """A new person invited to nothing yet: no password (an invite made the account)."""
    person = make_member(db, harbourline, "ana@harbourline.test", MemberRole.staff, accepted=False)
    person.needs_password = True
    db.commit()
    return person


def _membership_of(db, user, tenant) -> Membership:
    db.expire_all()
    return db.scalars(select(Membership).where(Membership.user_id == user.id,
                                               Membership.tenant_id == tenant.id)).one()


def preview(client, token):
    return client.post("/auth/invite/preview", json={"token": token}, headers=csrf_headers(client))


def test_two_organisations_links_work_side_by_side(db, client, ana, harbourline, bluebay):
    t_h, t_b = _link_for(db, ana, harbourline), _link_for(db, ana, bluebay)
    assert _accept(client, t_b).status_code == 204  # sets the password
    assert _accept(client, t_h, password=None).status_code == 204  # then just joins
    assert _membership_of(db, ana, harbourline).accepted_at and _membership_of(db, ana, bluebay).accepted_at


def test_resending_replaces_only_that_organisations_link(db, client, ana, harbourline, bluebay, monkeypatch):
    old_h, t_b = _link_for(db, ana, harbourline), _link_for(db, ana, bluebay)
    _later(monkeypatch, timedelta(minutes=2))
    new_h = _link_for(db, ana, harbourline)
    assert _refused(_accept(client, old_h))
    assert _accept(client, t_b).status_code == 204 and _accept(client, new_h, password=None).status_code == 204


def test_the_one_minute_wait_is_per_person_and_organisation(db, ana, harbourline, bluebay):
    _link_for(db, ana, harbourline)
    _link_for(db, ana, bluebay)  # another organisation: no wait
    with pytest.raises(verification_codes.Cooldown):
        _link_for(db, ana, harbourline)


def test_a_link_from_before_the_upgrade_still_accepts(db, client, ana, harbourline):
    from backend.services.membership_backfill import _rekey_invite_links

    old_token = verification_codes.issue_link(db, ana, verification_codes.INVITE, timedelta(hours=72))  # no target
    db.commit()
    _rekey_invite_links(db)
    db.commit()
    assert _accept(client, old_token).status_code == 204


def test_preview_names_the_organisation_and_never_spends_the_link(admin_client, client, invites_on):
    _invite(admin_client)
    token = _token(invites_on[-1])
    assert preview(client, token).json() == {"organisation": "Test Corp", "email": "new@test.com",
                                             "needs_password": True}
    assert _accept(client, token).status_code == 204


def test_preview_refuses_a_dead_link(client):
    resp = preview(client, "1.nope")
    assert (resp.status_code, resp.json()["detail"]) == (400, EXPIRED)


@pytest.fixture
def existing_invite(db, harbourline, bluebay):
    """Someone who already signs in to Bluebay, invited to Harbourline."""
    person = make_member(db, bluebay, "sam@bluebay.test", MemberRole.staff)
    person.token = _link_for(db, person, harbourline)
    return person


def test_an_existing_account_joins_without_a_password(db, client, existing_invite, harbourline):
    before = existing_invite.hashed_password
    assert preview(client, existing_invite.token).json()["needs_password"] is False
    assert _accept(client, existing_invite.token, password=None).status_code == 204
    assert _membership_of(db, existing_invite, harbourline).accepted_at is not None
    assert db.get(User, existing_invite.id).hashed_password == before


def test_an_existing_account_sending_a_password_is_refused(client, existing_invite):
    resp = _accept(client, existing_invite.token)
    assert resp.status_code == 422 and PASSWORD_NOT_NEEDED in resp.text
    assert _accept(client, existing_invite.token, password=None).status_code == 204  # the link stayed live


def test_a_new_account_needs_a_strong_password(db, client, ana, harbourline):
    token = _link_for(db, ana, harbourline)
    assert _accept(client, token, password=None).status_code == 422
    assert _accept(client, token, password="short").status_code == 422
    assert _accept(client, token).status_code == 204


@pytest.mark.parametrize("off", ["account", "membership", "organisation"])
def test_accepting_refuses_anything_switched_off(off, db, client, ana, harbourline):
    token = _link_for(db, ana, harbourline)
    if off == "account":
        ana.is_active = False
    elif off == "membership":
        _membership_of(db, ana, harbourline).is_active = False
    else:
        harbourline.is_active = False
    db.commit()
    assert _refused(_accept(client, token))


def test_a_failed_send_marks_that_membership_and_audits_that_organisation(admin_client, db, tenant, invites_on,
                                                                          monkeypatch):
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *args, **kwargs: (False, "Connection refused"))
    _invite(admin_client)
    m = _pending(db)
    failed = db.scalars(select(AuditEvent).where(AuditEvent.action == "user.invite_failed")).one()
    assert (m.invite_status, failed.tenant_id) == ("failed", m.tenant_id)


@pytest.fixture
def two_pending(db, ana, harbourline, bluebay):
    tokens = [_link_for(db, ana, harbourline), _link_for(db, ana, bluebay)]
    return ana, tokens


def test_an_email_change_withdraws_every_pending_link(app, db, client, two_pending, harbourline, bluebay,
                                                      super_admin_client):
    person, tokens = two_pending
    super_admin_client.put(f"/api/users/{person.id}", json={"email": "ana.new@example.com"}, headers=H)
    assert [_membership_of(db, person, t).invite_status for t in (harbourline, bluebay)] == ["failed", "failed"]
    assert all(_refused(_accept(client, t)) for t in tokens)


def test_switching_an_account_off_withdraws_every_pending_link(db, two_pending):
    person, _ = two_pending
    withdraw_invites(db, person)  # what the operator's switch-off calls
    db.commit()
    assert db.query(VerificationCode).filter_by(user_id=person.id, purpose="invite").count() == 0


def test_verify_link_checks_every_row(db, two_pending):
    person, tokens = two_pending
    with pytest.raises(verification_codes.CodeError):
        verification_codes.verify_link(db, f"{person.id}.wrong", verification_codes.INVITE)
    assert {verification_codes.verify_link(db, t, verification_codes.INVITE)[1].target for t in tokens} == {
        str(m.tenant_id) for m in db.get(User, person.id).memberships}


def test_accepting_while_someone_else_is_signed_in_changes_only_the_invited_account(
        admin_client, db, admin, existing_invite, harbourline):
    """Review Focus 5: a shared reception PC where an admin is signed in."""
    assert _accept(admin_client, existing_invite.token, password=None).status_code == 204
    assert _membership_of(db, existing_invite, harbourline).accepted_at is not None
    db.expire_all()
    assert len(db.get(User, admin.id).memberships) == 1
    assert admin_client.get("/auth/me").json()["email"] == admin.email
