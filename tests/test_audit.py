"""Audit log: who did what, when, from where — recorded for sign-ins and administration, never editable."""
import pytest
from sqlalchemy import select

from backend.models import AuditEvent, Membership, UserRole
from backend.services import audit_service
from backend.services.audit_service import record_in
from backend.services.scope import resolve_scope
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


def test_sign_ins_carry_no_organisation(client, db, admin):
    """A sign-in belongs to the account, not to one organisation: each organisation's log finds it through its
    members (org_view_clause)."""
    assert login(client, admin.email).status_code == 200
    (event,) = _events(db, "auth.login")
    assert (event.actor_id, event.actor_email, event.tenant_id) == (admin.id, admin.email, None)
    assert event.outcome == "success" and event.ip == "testclient"


def test_failed_sign_ins_are_recorded_without_the_password(client, db, admin, admin_client):
    login(client, admin.email, "Wrong!Password1")
    login(client, "nobody@example.com", "Wrong!Password2")
    failures = _events(db, "auth.login_failed")
    assert [e.subject for e in failures] == [admin.email, "nobody@example.com"]
    assert all(e.outcome == "failure" and e.actor_id is None and e.tenant_id is None for e in failures)
    # the organisation's admins still see attempts on their people, and only theirs
    assert ("auth.login_failed", admin.email) in actions_and_subjects(admin_client.get("/api/audit-events").json())
    assert "nobody@example.com" not in subjects(admin_client.get("/api/audit-events").json())
    assert "Wrong!Password" not in repr([e.details for e in failures])


def actions_and_subjects(page) -> set[tuple[str, str | None]]:
    return {(e["action"], e["subject"]) for e in page["items"]}


def subjects(page) -> set[str | None]:
    return {e["subject"] for e in page["items"]} | {e["actor_email"] for e in page["items"]}


def test_record_needs_an_explicit_organisation(db):
    with pytest.raises(TypeError):
        audit_service.record(db, "user.updated")


def test_record_in_takes_organisation_actor_and_role_from_the_scope(db, manager, tenant):
    e = record_in(db, resolve_scope(db, manager, tenant.id), "knowledge.note_added")
    assert (e.tenant_id, e.actor_id, e.actor_role) == (tenant.id, manager.id, "manager")


def test_an_operator_scope_records_super_admin(db, super_admin, tenant):
    assert record_in(db, resolve_scope(db, super_admin, tenant.id), "tenant.updated").actor_role == "super_admin"


def test_an_organisations_log_shows_its_current_members_sign_ins(admin_client, client, staff):
    login(client, staff.email)
    assert ("auth.login", staff.email) in actions_and_subjects(admin_client.get("/api/audit-events").json())


def test_it_never_shows_operators_or_other_organisations_people(admin_client, client, super_admin, outsider):
    login(client, super_admin.email)
    login(client, outsider.email)
    assert not {super_admin.email, outsider.email} & subjects(admin_client.get("/api/audit-events").json())


def test_a_former_members_sign_ins_drop_out(admin_client, client, db, staff):
    login(client, staff.email)
    db.delete(db.scalars(select(Membership).where(Membership.user_id == staff.id)).one())
    db.commit()
    assert staff.email not in subjects(admin_client.get("/api/audit-events").json())


def test_actor_role_is_returned(super_admin_client, db, manager, tenant):
    record_in(db, resolve_scope(db, manager, tenant.id), "knowledge.note_added")
    db.commit()
    items = super_admin_client.get(f"/api/audit-events?tenant_id={tenant.id}").json()["items"]
    assert items[0]["actor_role"] == "manager"


def test_migrations_add_actor_role_to_an_old_database(tmp_path):
    from sqlalchemy import create_engine, text

    from backend.database import run_migrations

    old = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with old.begin() as conn:
        conn.execute(text("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(text("CREATE TABLE audit_events (id INTEGER PRIMARY KEY, created_at DATETIME, action VARCHAR(64),"
                          " outcome VARCHAR(16), actor_id INTEGER, actor_email VARCHAR(254), tenant_id INTEGER,"
                          " subject VARCHAR(254), target_type VARCHAR(32), target_id VARCHAR(64), ip VARCHAR(64),"
                          " details JSON)"))
        conn.execute(text("INSERT INTO audit_events (id, action, outcome, details) VALUES (1, 'auth.login', "
                          "'success', '{}')"))
    run_migrations(old)
    run_migrations(old)  # safe to run twice
    with old.connect() as conn:
        assert conn.execute(text("SELECT actor_role FROM audit_events")).one() == (None,)


def test_audit_details_never_keep_secret_looking_values(db, admin):
    audit_service.record(db, "test.event", tenant_id=None, actor=admin, details={
        "password": "p", "nested": {"ami_secret": "s", "api_token": "t", "keep": 1}, "role": "admin"})
    db.commit()
    (event,) = _events(db, "test.event")
    assert event.details == {"nested": {"keep": 1}, "role": "admin"}


def test_audit_events_cannot_be_edited_or_deleted(db, admin):
    audit_service.record(db, "test.event", tenant_id=None, actor=admin)
    db.commit()
    (event,) = _events(db, "test.event")
    event.action = "something.else"
    with pytest.raises(PermissionError):
        db.commit()
    db.rollback()
    db.delete(db.get(AuditEvent, event.id))
    with pytest.raises(PermissionError):
        db.commit()


def test_user_administration_is_recorded(admin_client, db, viewer, tenant):
    members = f"/api/tenants/{tenant.id}/members"
    new = {"email": "new@test.com", "password": "N3w!UserPassw0rd", "full_name": "New User", "role": "staff",
           "invite": False}
    created = admin_client.post(members, json=new, headers=H).json()
    admin_client.put(f"{members}/{viewer.id}", json={"role": "admin"}, headers=H)
    admin_client.put(f"{members}/{viewer.id}/account", json={"full_name": "Vee"}, headers=H)
    admin_client.put(f"{members}/{viewer.id}/account", json={"password": "Br4nd!NewPassw0rd"}, headers=H)
    admin_client.delete(f"{members}/{created['user_id']}", headers=H)

    actions = [(e.action, e.target_id) for e in _events(db) if e.action.startswith("user.")]
    # Admins always have every switch on, so the role change also records the export switch going on.
    assert actions == [("user.created", str(created["user_id"])), ("user.role_changed", str(viewer.id)),
                       ("user.access_changed", str(viewer.id)),
                       ("user.updated", str(viewer.id)), ("user.password_reset", str(viewer.id)),
                       ("user.removed", str(created["user_id"]))]
    details = _events(db, "user.role_changed")[0].details
    assert (details["email"], details["from"], details["to"]) == (viewer.email, "Staff", "Admin")
    assert "members.invite" in details["caps"]["after"] and "members.invite" not in details["caps"]["before"]
    assert _events(db, "user.updated")[0].details["changes"] == {"full_name": ["Viewer", "Vee"]}
    assert {e.actor_role for e in _events(db) if e.action.startswith("user.")} == {"admin"}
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
        audit_service.record(db, "test.event", tenant_id=user.tenant_id, actor=user)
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
        audit_service.record(db, "auth.login" if i % 2 else "auth.login_failed", tenant_id=None, actor=super_admin,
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
