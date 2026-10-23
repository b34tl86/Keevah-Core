"""Organisation (tenant) changes appear in the audit log, without secrets or whole persona texts."""
from sqlalchemy import select

from backend.models import AuditEvent
from tests.conftest import make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}
NEW_TENANT = {
    "name": "Globex", "subdomain": "globex", "pbx_host": "10.0.0.5", "ami_username": "ami",
    "ami_password": "Sup3r-Secret-AMI", "ai_persona_prompt": "Be warm.", "ai_fallback_extension": "100",
}


def _events(db, action):
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)).all()


def test_creating_an_organisation_is_recorded_without_its_password(super_admin_client, db):
    created = super_admin_client.post("/api/tenants", json=NEW_TENANT, headers=H).json()
    (event,) = _events(db, "tenant.created")
    assert event.tenant_id == created["id"] and event.target_id == str(created["id"])
    assert event.details == {"name": "Globex", "subdomain": "globex"}
    assert "Sup3r-Secret-AMI" not in repr(event.details)


def test_settings_changes_record_before_and_after_but_never_secrets(admin_client, db, tenant):
    body = {"pbx_host": "10.0.0.9", "ai_fallback_extension": "200", "ai_persona_prompt": "A whole new persona.",
            "ami_password": "N3w-AMI-Secret"}
    assert admin_client.put(f"/api/tenants/{tenant.id}", json=body, headers=H).status_code == 200
    (event,) = _events(db, "tenant.updated")
    assert event.tenant_id == tenant.id and event.actor_email == "admin@test.com"
    assert event.details["changes"] == {"pbx_host": ["127.0.0.1", "10.0.0.9"], "ai_fallback_extension": ["100", "200"]}
    assert event.details["edited"] == ["ai_persona_prompt"]  # the text itself isn't copied into the log
    assert event.details["credentials_updated"] == ["ami_password"]
    assert "N3w-AMI-Secret" not in repr(event.details) and "A whole new persona" not in repr(event.details)


def test_saving_without_changes_records_nothing(admin_client, db, tenant):
    admin_client.put(f"/api/tenants/{tenant.id}", json={"pbx_host": tenant.pbx_host}, headers=H)
    assert _events(db, "tenant.updated") == []


def test_department_changes_are_recorded(admin_client, db, tenant):
    admin_client.put(f"/api/tenants/{tenant.id}", json={"department_extensions": {"billing": "1001"}}, headers=H)
    (event,) = _events(db, "tenant.updated")
    assert event.details["changes"]["department_extensions"] == [
        {"billing": "1001", "support": "1002"}, {"billing": "1001"}]


def test_deactivating_an_organisation_is_recorded(super_admin_client, db):
    other = make_tenant(db, name="Other", subdomain="other")
    super_admin_client.delete(f"/api/tenants/{other.id}", headers=H)
    (event,) = _events(db, "tenant.deactivated")
    assert event.tenant_id == other.id


def test_connection_tests_are_recorded_with_their_outcome(admin_client, db, tenant, monkeypatch):
    import backend.routers.tenants as tenants_router
    from backend.services.crypto import encrypt_value

    tenant.ami_password_enc = encrypt_value("ami-pass")
    db.commit()

    async def failing_ami(*_args, **_kwargs):
        return False, "Login refused"

    monkeypatch.setattr(tenants_router, "check_ami", failing_ami)
    admin_client.post(f"/api/tenants/{tenant.id}/test-pbx", headers=H)
    (event,) = _events(db, "tenant.pbx_tested")
    assert event.outcome == "failure" and event.details == {"detail": "Login refused"}


def test_admins_see_their_organisations_changes_in_the_audit_log(admin_client, tenant):
    admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_fallback_extension": "300"}, headers=H)
    items = admin_client.get("/api/audit-events?category=tenant").json()["items"]
    assert [e["action"] for e in items] == ["tenant.updated"]
