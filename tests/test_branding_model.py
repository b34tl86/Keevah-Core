"""Branding per organisation (#22), task 1: the data, the Manage branding permission and the super admin's
Allow branding switch."""
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import AuditEvent, BrandLogo, Tenant
from backend.permissions import BUILTIN_ROLES, PERSON_GRANTABLE, Cap
from tests.conftest import authenticate, make_member

H = {"X-CSRF-Token": "test-csrf-token"}


def audit(db, action) -> AuditEvent | None:
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id.desc())).first()


def test_a_new_organisation_has_no_branding(db, tenant):
    assert (tenant.branding_allowed, tenant.brand_color, tenant.email_footer) == (False, None, None)


def test_owner_and_admin_manage_branding_and_a_manager_does_not():
    assert Cap.BRANDING_MANAGE == "branding.manage"
    assert Cap.BRANDING_MANAGE in BUILTIN_ROLES["owner"].caps and Cap.BRANDING_MANAGE in BUILTIN_ROLES["admin"].caps
    for key in ("manager", "receptionist", "staff"):
        assert Cap.BRANDING_MANAGE not in BUILTIN_ROLES[key].caps, key


def test_it_can_be_given_to_one_person(app, db, tenant, owner_client):
    assert Cap.BRANDING_MANAGE in PERSON_GRANTABLE
    person = make_member(db, tenant, "brander@test.com", "manager")
    me = authenticate(TestClient(app), person)
    assert "branding.manage" not in me.get("/auth/me").json()["active"]["capabilities"]
    resp = owner_client.put(f"/api/tenants/{tenant.id}/members/{person.id}", headers=H,
                            json={"extra_caps": ["branding.manage"]})
    assert resp.status_code == 200, resp.text
    assert "branding.manage" in me.get("/auth/me").json()["active"]["capabilities"]


def test_a_super_admin_allows_branding_and_it_is_audited(super_admin_client, db, tenant):
    resp = super_admin_client.put(f"/api/tenants/{tenant.id}", json={"branding_allowed": True}, headers=H)
    assert resp.status_code == 200 and resp.json()["branding_allowed"] is True
    db.refresh(tenant)
    assert tenant.branding_allowed is True
    assert audit(db, "tenant.branding_allowed").details["changes"] == {"branding_allowed": [False, True]}
    assert audit(db, "tenant.updated") is None  # its own event, not a settings change

    super_admin_client.put(f"/api/tenants/{tenant.id}", json={"branding_allowed": False}, headers=H)
    assert audit(db, "tenant.branding_allowed").details["changes"] == {"branding_allowed": [True, False]}


def test_switching_it_off_keeps_the_stored_branding(super_admin_client, db, tenant):
    tenant.branding_allowed, tenant.brand_color, tenant.email_footer = True, "#336699", "Hello"
    db.commit()
    super_admin_client.put(f"/api/tenants/{tenant.id}", json={"branding_allowed": False}, headers=H)
    db.refresh(tenant)
    assert (tenant.brand_color, tenant.email_footer) == ("#336699", "Hello")


def test_an_owner_cannot_allow_branding(owner_client, admin_client, db, tenant):
    for client in (owner_client, admin_client):
        resp = client.put(f"/api/tenants/{tenant.id}", json={"branding_allowed": True}, headers=H)
        assert resp.status_code == 403
    db.refresh(tenant)
    assert tenant.branding_allowed is False
    assert audit(db, "tenant.branding_allowed") is None


def test_deleting_an_organisation_removes_its_logos(db, tenant):
    db.add(BrandLogo(tenant_id=tenant.id, variant="light", content_type="image/png", data=b"png"))
    db.commit()
    tenant_id = tenant.id
    db.delete(tenant)
    db.commit()
    assert db.scalars(select(BrandLogo).where(BrandLogo.tenant_id == tenant_id)).all() == []
    assert db.get(Tenant, tenant_id) is None
