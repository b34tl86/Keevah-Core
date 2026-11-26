"""/api/users: accounts across the platform, for operators only. People in an organisation are the members API's
(tests/test_members_router.py)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import AuditEvent, MemberRole, User, UserRole, VerificationCode
from backend.services.memberships import LAST_OWNER
from tests.conftest import add_membership, authenticate, login, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
OPERATOR = {"email": "New.Operator@Example.com", "full_name": "New Operator", "password": "N3w!UserPassw0rd"}


def by_email(rows: list[dict]) -> dict[str, dict]:
    return {r["email"]: r for r in rows}


def last_audit(db, action) -> AuditEvent:
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id.desc())).first()


@pytest.mark.parametrize("person", ["owner_client", "admin_client", "manager_client", "staff_client"])
def test_the_users_api_is_for_operators_only(person, request):
    client = request.getfixturevalue(person)
    assert client.get("/api/users").status_code == 403
    assert client.post("/api/users", json=OPERATOR, headers=H).status_code == 403


def test_an_operator_lists_accounts_with_their_organisation_count(super_admin_client, shared_staff, staff):
    rows = by_email(super_admin_client.get("/api/users").json())
    assert rows[shared_staff.email]["organisations"] == 2 and rows[staff.email]["organisations"] == 1
    assert rows["root@example.com"]["is_super_admin"] is True and rows["root@example.com"]["organisations"] == 0
    assert "role" not in rows[staff.email] and "tenant_id" not in rows[staff.email]


def test_an_operator_creates_another_operator(super_admin_client, client, db):
    body = super_admin_client.post("/api/users", json=OPERATOR, headers=H).json()
    assert (body["email"], body["is_super_admin"], body["organisations"]) == ("new.operator@example.com", True, 0)
    assert login(client, "new.operator@example.com", OPERATOR["password"]).status_code == 200
    assert last_audit(db, "user.created").actor_role == "super_admin"


def test_a_taken_email_is_named_as_such(super_admin_client, staff):
    resp = super_admin_client.post("/api/users", json={**OPERATOR, "email": staff.email}, headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (409, "A user with this email already exists")


def test_a_weak_password_is_refused(super_admin_client):
    resp = super_admin_client.post("/api/users", json={**OPERATOR, "password": "short"}, headers=H)
    assert resp.status_code == 422 and resp.json()["detail"][0]["loc"] == ["body", "password"]


def test_switching_an_account_off_everywhere_respects_each_organisations_last_owner(super_admin_client, owner):
    resp = super_admin_client.delete(f"/api/users/{owner.id}", headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (409, LAST_OWNER)


def test_switching_an_account_off_signs_it_out_of_every_organisation(super_admin_client, app, db, shared_staff):
    theirs = authenticate(TestClient(app), shared_staff)
    assert super_admin_client.delete(f"/api/users/{shared_staff.id}", headers=H).status_code == 204
    db.expire_all()
    assert db.get(User, shared_staff.id).is_active is False and theirs.get("/auth/me").status_code == 401
    assert last_audit(db, "user.deactivated").tenant_id is None
    back = super_admin_client.put(f"/api/users/{shared_staff.id}", json={"is_active": True}, headers=H)
    assert back.status_code == 200 and back.json()["is_active"] is True


def test_an_owner_can_go_while_another_owner_stays(super_admin_client, db, tenant, owner):
    other = make_member(db, tenant, "second.owner@test.com", MemberRole.owner)
    assert super_admin_client.delete(f"/api/users/{other.id}", headers=H).status_code == 204


def test_an_operator_edits_an_account_and_a_new_password_signs_it_out(super_admin_client, app, db, staff, mail_server):
    theirs = authenticate(TestClient(app), staff)
    body = super_admin_client.put(f"/api/users/{staff.id}", json={"full_name": "Sam Staff",
                                                                    "password": "Br4nd!NewPassw0rd"},
                                  headers=H).json()
    assert body["full_name"] == "Sam Staff" and theirs.get("/auth/me").status_code == 401
    assert last_audit(db, "user.password_reset").actor_role == "super_admin"


def test_operators_cannot_lock_themselves_out(super_admin_client, super_admin):
    assert super_admin_client.delete(f"/api/users/{super_admin.id}", headers=H).status_code == 400
    assert super_admin_client.put(f"/api/users/{super_admin.id}", json={"is_active": False},
                                  headers=H).status_code == 400
    assert super_admin_client.put(f"/api/users/{super_admin.id}", json={"password": "Br4nd!NewPassw0rd"},
                                  headers=H).status_code == 400


def test_an_unknown_account_is_404(super_admin_client):
    assert super_admin_client.get("/api/users/99999").status_code == 404


def test_switching_an_account_off_withdraws_its_invites(super_admin_client, db, tenant, bluebay, invites_on,
                                                       owner_client):
    owner_client.post(f"/api/tenants/{tenant.id}/members", json={"email": "ana@example.com",
                                                                 "full_name": "Ana Kaya", "role": "staff"},
                      headers=H)
    ana = db.scalars(select(User).where(User.email == "ana@example.com")).one()
    add_membership(db, ana, bluebay, MemberRole.staff, accepted=False)
    super_admin_client.delete(f"/api/users/{ana.id}", headers=H)
    db.expire_all()
    assert [m.invite_status for m in db.get(User, ana.id).memberships] == ["failed", "failed"]
    assert db.scalars(select(VerificationCode).where(VerificationCode.user_id == ana.id)).all() == []


def test_the_user_role_keeps_its_values_until_the_clean_up():
    assert {r.value for r in UserRole} == {"super_admin", "admin", "viewer", "member"}


def test_an_operator_can_permanently_delete_another_operator(super_admin_client, db):
    created = super_admin_client.post("/api/users", json=OPERATOR, headers=H).json()
    resp = super_admin_client.delete(f"/api/users/{created['id']}/permanent", headers=H)
    assert resp.status_code == 204
    db.expire_all()
    assert db.get(User, created["id"]) is None
    audit = last_audit(db, "user.deleted")
    assert audit.tenant_id is None and audit.target_id == str(created["id"])


def test_permanent_delete_refuses_self_and_last_owner(super_admin_client, super_admin, owner):
    assert super_admin_client.delete(f"/api/users/{super_admin.id}/permanent", headers=H).status_code == 400
    resp = super_admin_client.delete(f"/api/users/{owner.id}/permanent", headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (409, LAST_OWNER)
    assert super_admin_client.delete("/api/users/99999/permanent", headers=H).status_code == 404
