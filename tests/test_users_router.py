import re
from dataclasses import dataclass
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from backend.config import settings
from backend.database import utcnow
from backend.models import MemberRole, Membership, User, UserRole, VerificationCode
from backend.services import email_service, verification_codes
from backend.services.memberships import LAST_OWNER
from tests.conftest import (
    DEFAULT_PASSWORD,
    _hash,
    authenticate,
    code_in,
    csrf_headers,
    login,
    make_tenant,
    make_user,
)

H = {"X-CSRF-Token": "test-csrf-token"}
NEW_USER = {"email": "new@test.com", "password": "N3w!UserPassw0rd", "full_name": "New User", "role": "viewer"}


def test_admin_can_create_user_in_own_tenant(admin_client, tenant):
    resp = admin_client.post("/api/users", json=NEW_USER, headers=H)
    assert resp.status_code == 201
    body = resp.json()
    assert body["tenant_id"] == tenant.id
    assert "password" not in body and "hashed_password" not in body


def test_admin_cannot_create_user_in_other_tenant(admin_client, db):
    other = make_tenant(db, "Other", "other")
    resp = admin_client.post("/api/users", json={**NEW_USER, "tenant_id": other.id}, headers=H)
    assert resp.status_code == 403


def test_admin_cannot_create_super_admin(admin_client):
    resp = admin_client.post("/api/users", json={**NEW_USER, "role": "super_admin"}, headers=H)
    assert resp.status_code == 403


def test_viewer_cannot_manage_users(viewer_client):
    assert viewer_client.post("/api/users", json=NEW_USER, headers=H).status_code == 403
    assert viewer_client.get("/api/users").status_code == 403


def test_duplicate_email_conflicts(admin_client):
    admin_client.post("/api/users", json=NEW_USER, headers=H)
    resp = admin_client.post("/api/users", json={**NEW_USER, "email": "NEW@test.com"}, headers=H)
    assert resp.status_code == 409


def test_super_admin_must_assign_tenant_to_tenant_roles(super_admin_client, tenant):
    assert super_admin_client.post("/api/users", json=NEW_USER, headers=H).status_code == 422
    resp = super_admin_client.post("/api/users", json={**NEW_USER, "role": "admin", "tenant_id": tenant.id}, headers=H)
    assert resp.status_code == 201


def test_super_admin_role_cannot_belong_to_tenant(super_admin_client, tenant):
    resp = super_admin_client.post(
        "/api/users", json={**NEW_USER, "role": "super_admin", "tenant_id": tenant.id}, headers=H
    )
    assert resp.status_code == 422


def test_admin_lists_only_own_tenant_users(admin_client, db, admin, viewer):
    other = make_tenant(db, "Other", "other")
    make_user(db, "outsider@other.com", UserRole.viewer, other)
    emails = {u["email"] for u in admin_client.get("/api/users").json()}
    assert emails == {admin.email, viewer.email}


def test_admin_cannot_read_other_tenant_user(admin_client, db):
    other = make_tenant(db, "Other", "other")
    outsider = make_user(db, "outsider@other.com", UserRole.viewer, other)
    assert admin_client.get(f"/api/users/{outsider.id}").status_code == 404
    assert admin_client.put(f"/api/users/{outsider.id}", json={"full_name": "X"}, headers=H).status_code == 404


def test_password_change_revokes_target_sessions(app, admin_client, viewer):
    viewer_client = authenticate(TestClient(app), viewer)
    assert viewer_client.get("/auth/me").status_code == 200
    resp = admin_client.put(f"/api/users/{viewer.id}", json={"password": "Br4nd!NewPassw0rd"}, headers=H)
    assert resp.status_code == 200
    assert viewer_client.get("/auth/me").status_code == 401


def test_admin_cannot_promote_to_super_admin(admin_client, viewer):
    resp = admin_client.put(f"/api/users/{viewer.id}", json={"role": "super_admin"}, headers=H)
    assert resp.status_code == 403


def test_users_cannot_lock_themselves_out(admin_client, admin):
    assert admin_client.put(f"/api/users/{admin.id}", json={"is_active": False}, headers=H).status_code == 400
    assert admin_client.put(f"/api/users/{admin.id}", json={"role": "viewer"}, headers=H).status_code == 400
    assert admin_client.delete(f"/api/users/{admin.id}", headers=H).status_code == 400


def test_delete_deprovisions_user(admin_client, client, db, viewer):
    assert admin_client.delete(f"/api/users/{viewer.id}", headers=H).status_code == 204
    # Switched off in this organisation: their membership, never the login itself.
    assert membership(db, viewer).is_active is False and db.get(User, viewer.id).is_active is True
    assert admin_client.get(f"/api/users/{viewer.id}").json()["is_active"] is False
    assert login(client, viewer.email).status_code == 401


# ------------------------------------------------------------------ legacy writes keep the membership in step

BASE = "https://app.keevah.test"
INVITED_PASSWORD = "Fresh!Passw0rd-26"


def _membership(db, email) -> Membership:
    db.expire_all()
    return db.scalars(select(Membership).join(User, User.id == Membership.user_id).where(User.email == email)).one()


def membership_role(db, email) -> str:
    return _membership(db, email).role.value


def access_of(db, email) -> tuple:
    m = _membership(db, email)
    return m.role.value, m.can_read_transcripts, m.can_export, m.departments


def membership(db, user) -> Membership:
    return _membership(db, user.email)


def _both(db, email) -> tuple[User, Membership]:
    db.expire_all()
    user = db.scalars(select(User).where(User.email == email)).one()
    (membership,) = user.memberships
    return user, membership


@dataclass
class Scene:
    admin: TestClient
    client: TestClient
    db: object
    outbox: list
    monkeypatch: object


def _create(s: Scene, email="p@test.com", role="viewer") -> dict:
    resp = s.admin.post("/api/users", json={**NEW_USER, "email": email, "role": role}, headers=H)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _invite(s: Scene, email="p@test.com", role="viewer") -> dict:
    resp = s.admin.post("/api/users", json={"email": email, "full_name": "Pat", "role": role, "invite": True},
                        headers=H)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _put(s: Scene, user_id, **changes) -> None:
    resp = s.admin.put(f"/api/users/{user_id}", json=changes, headers=H)
    assert resp.status_code == 200, resp.text


def _link(s: Scene) -> str:
    return re.search(r"#token=([A-Za-z0-9_.\-]+)", [m for m in s.outbox if "#token=" in m["text"]][-1]["text"]).group(1)


def created(s):
    _create(s)
    return _both(s.db, "p@test.com")


def invited(s):
    _invite(s)
    return _both(s.db, "p@test.com")


def promoted(s):
    _put(s, _create(s)["id"], role="admin")
    return _both(s.db, "p@test.com")


def demoted(s):
    _create(s, "boss@test.com", role="admin")  # the Owner: the organisation had none
    _put(s, _create(s, role="admin")["id"], role="viewer")
    return _both(s.db, "p@test.com")


def switched_off(s):
    _put(s, _create(s)["id"], is_active=False)
    return _both(s.db, "p@test.com")


def switched_on_again(s):
    _create(s, "boss@test.com", role="admin")  # the Owner: the organisation had none
    user_id = _create(s, role="admin")["id"]
    _put(s, user_id, is_active=False)
    _put(s, user_id, is_active=True)
    return _both(s.db, "p@test.com")


def deleted(s):
    assert s.admin.delete(f"/api/users/{_create(s)['id']}", headers=H).status_code == 204
    return _both(s.db, "p@test.com")


def resent(s):
    user_id = _invite(s)["id"]
    later = utcnow() + timedelta(minutes=2)  # past the minute's wait between links
    s.monkeypatch.setattr(verification_codes, "utcnow", lambda: later)
    assert s.admin.post(f"/api/users/{user_id}/invite", headers=H).status_code == 202
    return _both(s.db, "p@test.com")


def invite_failed(s):
    s.monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **kw: (False, "Connection refused"))
    _invite(s)
    return _both(s.db, "p@test.com")


def accepted(s):
    _invite(s)
    resp = s.client.post("/auth/invite/accept", json={"token": _link(s), "password": INVITED_PASSWORD},
                         headers=csrf_headers(s.client))
    assert resp.status_code == 204, resp.text
    return _both(s.db, "p@test.com")


def email_changed_by_an_admin(s):
    _put(s, _invite(s)["id"], email="moved@test.com")  # the link went to the old address
    return _both(s.db, "moved@test.com")


def password_reset_by_the_invited_person(s):  # POST /auth/password-reset/confirm: cancel_invite
    _invite(s)
    asked = s.client.post("/auth/password-reset/request", json={"email": "p@test.com"},
                          headers=csrf_headers(s.client))
    assert asked.status_code == 202
    done = s.client.post("/auth/password-reset/confirm",
                         json={"email": "p@test.com", "code": code_in(s.outbox[-1]), "new_password": INVITED_PASSWORD},
                         headers=csrf_headers(s.client))
    assert done.status_code == 200, done.text
    return _both(s.db, "p@test.com")


def password_set_by_an_admin(s):  # cancel_invite from the users router
    _put(s, _invite(s)["id"], password="Br4nd!NewPassw0rd")
    return _both(s.db, "p@test.com")


def invited_person_switched_off(s):  # withdraw_invite on deactivation
    _put(s, _invite(s)["id"], is_active=False)
    return _both(s.db, "p@test.com")


# An email change the invited person confirms themselves (POST /auth/email/confirm) left the list: still invited,
# they belong nowhere yet, so a session of theirs is refused (test_an_invited_person_has_no_session_to_change_email_in).
LEGACY_WRITES = [created, invited, promoted, demoted, switched_off, switched_on_again, deleted, resent,
                 invite_failed, accepted, email_changed_by_an_admin, password_reset_by_the_invited_person,
                 password_set_by_an_admin, invited_person_switched_off]


def test_first_admin_of_an_organisation_without_an_owner_becomes_owner(super_admin_client, db, tenant):
    for email in ("first@test.com", "second@test.com"):
        resp = super_admin_client.post(
            "/api/users", json={**NEW_USER, "email": email, "role": "admin", "tenant_id": tenant.id}, headers=H)
        assert resp.status_code == 201
    assert membership_role(db, "first@test.com") == "owner" and membership_role(db, "second@test.com") == "admin"


def test_a_new_viewer_is_staff_with_transcripts_and_no_export(admin_client, db):
    assert admin_client.post("/api/users", json={**NEW_USER, "email": "v@test.com"}, headers=H).status_code == 201
    assert access_of(db, "v@test.com") == ("staff", True, False, None)


@pytest.mark.parametrize("write", LEGACY_WRITES, ids=lambda w: w.__name__)
def test_after_each_legacy_write_the_account_and_membership_agree(write, admin_client, client, mail_server,
                                                                  monkeypatch, db):
    monkeypatch.setattr(settings, "public_base_url", BASE)  # invites are available
    u, m = write(Scene(admin_client, client, db, mail_server, monkeypatch))
    response = admin_client.get(f"/api/users/{u.id}").json()  # what the Users page shows for them now
    assert (m.role in (MemberRole.owner, MemberRole.admin)) == (u.role == UserRole.admin)
    # On or off lives on the membership: the page reports it, and the login itself stays on.
    assert m.is_active == response["is_active"] and u.is_active is True
    assert m.invite_status == u.invite_status
    assert m.tenant_id == u.tenant_id
    # Made by an invite and no password chosen yet: exactly while the invite is out (pending, or failed).
    assert u.needs_password == (u.invite_status is not None)
    if u.role == UserRole.viewer:
        assert (m.role, m.can_read_transcripts, m.can_export, m.departments) == (MemberRole.staff, True, False, None)
    else:
        assert (m.can_read_transcripts, m.can_export, m.departments) == (True, True, None)


def test_demoting_the_only_owner_on_the_users_page_is_refused(super_admin_client, db, tenant):
    boss = super_admin_client.post(
        "/api/users", json={**NEW_USER, "email": "boss@test.com", "role": "admin", "tenant_id": tenant.id},
        headers=H).json()
    assert membership_role(db, "boss@test.com") == "owner"
    resp = super_admin_client.put(f"/api/users/{boss['id']}", json={"role": "viewer"}, headers=H)
    assert resp.status_code == 409 and resp.json()["detail"] == LAST_OWNER
    # Switching them off, or deprovisioning them, would leave no Owner too.
    for refused in (super_admin_client.put(f"/api/users/{boss['id']}", json={"is_active": False}, headers=H),
                    super_admin_client.delete(f"/api/users/{boss['id']}", headers=H)):
        assert refused.status_code == 409 and refused.json()["detail"] == LAST_OWNER
    user, membership = _both(db, "boss@test.com")
    assert (user.role, user.is_active, membership.role, membership.is_active) == (
        UserRole.admin, True, MemberRole.owner, True)


def test_an_owner_can_go_while_another_owner_stays(super_admin_client, db, tenant):
    first, second = (super_admin_client.post(
        "/api/users", json={**NEW_USER, "email": email, "role": "admin", "tenant_id": tenant.id}, headers=H).json()
        for email in ("first@test.com", "second@test.com"))
    db.execute(update(Membership).where(Membership.user_id == second["id"]).values(role=MemberRole.owner))
    db.commit()
    resp = super_admin_client.put(f"/api/users/{first['id']}", json={"is_active": False}, headers=H)
    assert resp.status_code == 200 and _membership(db, "first@test.com").is_active is False


def test_a_new_invite_link_names_its_organisation(admin_client, super_admin_client, mail_server, monkeypatch, db,
                                                  tenant):
    monkeypatch.setattr(settings, "public_base_url", BASE)
    person = admin_client.post("/api/users", json={"email": "p@test.com", "full_name": "Pat", "role": "viewer",
                                                   "invite": True}, headers=H).json()
    operator = super_admin_client.post("/api/users", json={"email": "op@test.com", "full_name": "Op",
                                                           "role": "super_admin", "invite": True}, headers=H).json()
    db.expire_all()
    targets = {row.user_id: row.target for row in db.scalars(select(VerificationCode).where(
        VerificationCode.purpose == verification_codes.INVITE))}
    assert targets == {person["id"]: str(tenant.id), operator["id"]: None}  # an operator is in no organisation
    assert db.query(Membership).filter_by(user_id=operator["id"]).count() == 0


def test_the_new_member_role_widens_no_legacy_check():
    """UserRole gained "member" (people whose roles live on their memberships). The old role checks mustn't let such
    an account through on its role alone."""
    from backend.dependencies import ADMIN_ROLES, ALL_ROLES, SUPER_ADMIN_ONLY

    assert (ALL_ROLES, ADMIN_ROLES, SUPER_ADMIN_ONLY) == (["super_admin", "admin", "viewer"],
                                                          ["super_admin", "admin"], ["super_admin"])


def test_the_users_page_never_makes_a_member_account(admin_client, super_admin_client, viewer, tenant):
    made = super_admin_client.post("/api/users", json={**NEW_USER, "role": "member", "tenant_id": tenant.id},
                                   headers=H)
    changed = admin_client.put(f"/api/users/{viewer.id}", json={"role": "member"}, headers=H)
    assert (made.status_code, changed.status_code) == (422, 422)


def test_a_taken_email_is_named_as_such(admin_client, viewer, admin):
    made = admin_client.post("/api/users", json={**NEW_USER, "email": admin.email}, headers=H)
    moved = admin_client.put(f"/api/users/{viewer.id}", json={"email": admin.email}, headers=H)
    for resp in (made, moved):
        assert (resp.status_code, resp.json()["detail"]) == (409, "A user with this email already exists")


@pytest.mark.parametrize("write", ["create", "update"])
def test_any_other_conflict_is_never_called_a_taken_email(write, admin_client, viewer, monkeypatch):
    """A bug that writes a second membership must surface as the error it is, not as "email already exists"."""
    from backend.services import memberships

    real = memberships.mirror_legacy_user

    def doubled(db, user):
        membership = real(db, user)
        db.add(Membership(user_id=user.id, tenant_id=user.tenant_id, role=MemberRole.staff))
        return membership

    monkeypatch.setattr(memberships, "mirror_legacy_user", doubled)
    with pytest.raises(IntegrityError, match="memberships"):
        if write == "create":
            admin_client.post("/api/users", json=NEW_USER, headers=H)
        else:
            admin_client.put(f"/api/users/{viewer.id}", json={"full_name": "Val"}, headers=H)


def test_an_invite_marks_the_account_as_needing_a_password(admin_client, super_admin_client, mail_server, monkeypatch,
                                                          db):
    monkeypatch.setattr(settings, "public_base_url", BASE)
    invited = admin_client.post("/api/users", json={"email": "p@test.com", "full_name": "Pat", "role": "viewer",
                                                    "invite": True}, headers=H).json()
    operator = super_admin_client.post("/api/users", json={"email": "op@test.com", "full_name": "Op",
                                                           "role": "super_admin", "invite": True}, headers=H).json()
    with_password = admin_client.post("/api/users", json={**NEW_USER, "email": "set@test.com"}, headers=H).json()
    db.expire_all()
    assert [db.get(User, u["id"]).needs_password for u in (invited, operator, with_password)] == [True, True, False]


# ------------------------------------------------------------------ on or off lives on the membership


def test_switching_someone_off_on_the_users_page_switches_their_membership(admin_client, client, db, viewer):
    body = admin_client.put(f"/api/users/{viewer.id}", json={"is_active": False}, headers=H).json()
    assert body["is_active"] is False and membership(db, viewer).is_active is False and viewer.is_active is True
    assert login(client, viewer.email).status_code == 401
    admin_client.put(f"/api/users/{viewer.id}", json={"is_active": True}, headers=H)
    assert login(client, viewer.email).status_code == 200


def test_someone_switched_off_in_their_organisation_shows_as_off_in_the_list(admin_client, db, viewer):
    membership(db, viewer).is_active = False  # as the Members page will switch people off
    db.commit()
    listed = {u["email"]: u["is_active"] for u in admin_client.get("/api/users").json()}
    assert listed[viewer.email] is False
    # And the Users page can switch them back on.
    assert admin_client.put(f"/api/users/{viewer.id}", json={"is_active": True}, headers=H).json()["is_active"] is True
    assert membership(db, viewer).is_active is True


def test_switching_an_operator_off_switches_their_login(super_admin_client, client, db):
    other = make_user(db, "op2@example.com", UserRole.super_admin)
    body = super_admin_client.put(f"/api/users/{other.id}", json={"is_active": False}, headers=H).json()
    db.expire_all()
    assert body["is_active"] is False and db.get(User, other.id).is_active is False  # no membership to switch
    assert login(client, other.email).status_code == 401


def test_an_invited_person_has_no_session_to_change_email_in(admin_client, client, mail_server, monkeypatch, db):
    monkeypatch.setattr(settings, "public_base_url", BASE)
    s = Scene(admin_client, client, db, mail_server, monkeypatch)
    _invite(s)
    user, _ = _both(db, "p@test.com")
    user.hashed_password = _hash(DEFAULT_PASSWORD)  # a password they know, and a session, while still invited
    db.commit()
    person = authenticate(client, user)
    asked = person.post("/auth/email/request", json={"current_password": DEFAULT_PASSWORD,
                                                    "new_email": "moved@test.com"}, headers=H)
    assert asked.status_code == 401
    user, m = _both(db, "p@test.com")
    assert (m.invite_status, user.invite_status, user.needs_password) == ("pending", "pending", True)


def test_someone_v1_left_without_a_membership_is_switched_off_and_on_through_one(admin_client, client, db, viewer):
    db.delete(membership(db, viewer))  # as the first-start move left an account it couldn't move
    db.commit()
    off = admin_client.put(f"/api/users/{viewer.id}", json={"is_active": False}, headers=H)
    assert off.status_code == 200 and off.json()["is_active"] is False
    assert membership(db, viewer).is_active is False and db.get(User, viewer.id).is_active is True  # never the login
    assert login(client, viewer.email).status_code == 401
    on = admin_client.put(f"/api/users/{viewer.id}", json={"is_active": True}, headers=H)
    assert on.status_code == 200 and on.json()["is_active"] is True and membership(db, viewer).is_active is True
    assert login(client, viewer.email).status_code == 200


LOGIN_OFF = "This person's sign-in is switched off everywhere, so they can't be switched on here."


def test_switching_on_someone_whose_login_is_off_is_refused_and_changes_nothing(app, admin_client, db, viewer):
    from backend.models import AuditEvent, UserSession

    authenticate(TestClient(app), viewer)  # a session of theirs
    viewer.is_active = False  # the login itself switched off (an operator's switch)
    db.commit()
    resp = admin_client.put(f"/api/users/{viewer.id}", json={"is_active": True}, headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (409, LOGIN_OFF)
    db.expire_all()
    assert db.query(UserSession).filter_by(user_id=viewer.id).count() == 1  # not revoked
    assert db.query(AuditEvent).filter_by(action="user.reactivated").count() == 0
    assert db.get(User, viewer.id).is_active is False and membership(db, viewer).is_active is True
