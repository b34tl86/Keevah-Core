"""Audit log: who did what, when, from where — recorded for sign-ins and administration, never editable."""
import pytest
from sqlalchemy import select

from backend.models import AuditEvent, UserRole
from backend.services import audit_service
from tests.conftest import (
    DEFAULT_PASSWORD,
    authenticate,
    login,
    make_call_log,
    make_tenant,
    make_user,
)

H = {"X-CSRF-Token": "test-csrf-token"}


def _events(db, action=None):
    db.expire_all()
    query = select(AuditEvent).order_by(AuditEvent.id)
    if action:
        query = query.where(AuditEvent.action == action)
    return db.scalars(query).all()


def test_successful_sign_in_is_recorded_with_actor_tenant_and_address(client, db, admin):
    assert login(client, admin.email).status_code == 200
    (event,) = _events(db, "auth.login")
    assert (event.actor_id, event.actor_email, event.tenant_id) == (admin.id, admin.email, admin.tenant_id)
    assert event.outcome == "success" and event.ip == "testclient"


def test_failed_sign_ins_are_recorded_without_the_password(client, db, admin):
    login(client, admin.email, "Wrong!Password1")
    login(client, "nobody@example.com", "Wrong!Password2")
    failures = _events(db, "auth.login_failed")
    assert [e.subject for e in failures] == [admin.email, "nobody@example.com"]
    assert all(e.outcome == "failure" and e.actor_id is None for e in failures)
    assert failures[0].tenant_id == admin.tenant_id  # the organisation's admins can see attempts on their users
    assert "Wrong!Password" not in repr([e.details for e in failures])


def test_audit_details_never_keep_secret_looking_values(db, admin):
    audit_service.record(db, "test.event", actor=admin, details={
        "password": "p", "nested": {"ami_secret": "s", "api_token": "t", "keep": 1}, "role": "admin"})
    db.commit()
    (event,) = _events(db, "test.event")
    assert event.details == {"nested": {"keep": 1}, "role": "admin"}


def test_audit_events_cannot_be_edited_or_deleted(db, admin):
    audit_service.record(db, "test.event", actor=admin)
    db.commit()
    (event,) = _events(db, "test.event")
    event.action = "something.else"
    with pytest.raises(PermissionError):
        db.commit()
    db.rollback()
    db.delete(db.get(AuditEvent, event.id))
    with pytest.raises(PermissionError):
        db.commit()


def test_user_administration_is_recorded(admin_client, db, viewer):
    new = {"email": "new@test.com", "password": "N3w!UserPassw0rd", "full_name": "New User", "role": "viewer"}
    created = admin_client.post("/api/users", json=new, headers=H).json()
    admin_client.put(f"/api/users/{viewer.id}", json={"role": "admin", "full_name": "Vee"}, headers=H)
    admin_client.put(f"/api/users/{viewer.id}", json={"password": "Br4nd!NewPassw0rd"}, headers=H)
    admin_client.delete(f"/api/users/{created['id']}", headers=H)

    actions = [(e.action, e.target_id) for e in _events(db) if e.action.startswith("user.")]
    assert actions == [("user.created", str(created["id"])), ("user.updated", str(viewer.id)),
                       ("user.password_reset", str(viewer.id)), ("user.deactivated", str(created["id"]))]
    updated = _events(db, "user.updated")[0]
    assert updated.details["changes"] == {"role": ["viewer", "admin"], "full_name": ["Viewer", "Vee"]}
    assert "Br4nd" not in repr([e.details for e in _events(db)])


def test_call_log_exports_are_recorded(admin_client, db, tenant):
    make_call_log(db, tenant)
    assert admin_client.get("/api/call-logs/export?caller_name=John").status_code == 200
    (event,) = _events(db, "call_logs.exported")
    assert event.details == {"rows": 1, "filters": {"caller_name": "John"}}


def test_super_admin_sees_every_event(super_admin_client, client, db, admin):
    login(client, admin.email, "Wrong!Password1")
    body = super_admin_client.get("/api/audit-events").json()
    assert body["total"] == 1 and body["items"][0]["action"] == "auth.login_failed"
    assert set(body["items"][0]) >= {"id", "created_at", "actor_email", "action", "outcome", "ip", "subject", "details"}


def test_admins_see_only_their_organisations_events(app, db, admin, super_admin):
    other = make_tenant(db, name="Other", subdomain="other")
    other_admin = make_user(db, "boss@other.com", UserRole.admin, other)
    for user in (admin, other_admin, super_admin):
        audit_service.record(db, "test.event", actor=user)
    db.commit()

    from fastapi.testclient import TestClient
    body = authenticate(TestClient(app), admin).get("/api/audit-events").json()
    assert [e["actor_email"] for e in body["items"]] == [admin.email]
    elsewhere = authenticate(TestClient(app), admin).get(f"/api/audit-events?tenant_id={other.id}")
    assert (elsewhere.status_code, elsewhere.json()["detail"]) == (404, "Organisation not found")


def test_viewers_and_anonymous_users_cannot_read_the_audit_log(viewer_client, client):
    assert viewer_client.get("/api/audit-events").status_code == 403
    assert client.get("/api/audit-events").status_code == 401


def test_audit_log_filters_and_pages(super_admin_client, db, super_admin):
    for i in range(30):
        audit_service.record(db, "auth.login" if i % 2 else "auth.login_failed", actor=super_admin,
                             outcome="success" if i % 2 else "failure")
    db.commit()
    page = super_admin_client.get("/api/audit-events?action=auth.login_failed&page=2&page_size=10").json()
    assert page["total"] == 15 and len(page["items"]) == 5 and page["page"] == 2
    assert {e["action"] for e in page["items"]} == {"auth.login_failed"}
    newest_first = super_admin_client.get("/api/audit-events?outcome=success").json()["items"]
    assert [e["id"] for e in newest_first] == sorted((e["id"] for e in newest_first), reverse=True)


def test_password_is_never_in_an_audit_response(super_admin_client, client, admin):
    login(client, admin.email, DEFAULT_PASSWORD + "x")
    assert DEFAULT_PASSWORD not in super_admin_client.get("/api/audit-events").text
