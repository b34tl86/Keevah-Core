from fastapi.testclient import TestClient

from backend.models import User, UserRole
from tests.conftest import authenticate, make_tenant, make_user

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


def test_delete_deprovisions_user(admin_client, db, viewer):
    assert admin_client.delete(f"/api/users/{viewer.id}", headers=H).status_code == 204
    db.expire_all()
    assert db.get(User, viewer.id).is_active is False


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
