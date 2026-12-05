"""Contacts has its own permissions (#61): the routes ask for contacts.view / edit / delete, dial_out.manage keeps
only the switch, the prefix, PINs and caller settings, and the upgrade keeps contacts for custom roles that had them."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import AuditEvent, Contact, Role, SystemSetting
from backend.permissions import Cap
from backend.services import contacts_caps_backfill, roles
from tests.conftest import authenticate, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
ALL_THREE = ["contacts.delete", "contacts.edit", "contacts.view"]


def custom_role(db, tenant, name, *caps):
    role = Role(tenant_id=tenant.id, name=name, description="", caps=sorted(c.value for c in caps), is_builtin=False)
    db.add(role)
    db.commit()
    return role


def client_for(app, db, tenant, email, role="manager", **access):
    return authenticate(TestClient(app), make_member(db, tenant, email, role, **access))


@pytest.fixture
def contact(db, tenant):
    c = Contact(tenant_id=tenant.id, name="Ahmed", number="+971501234567", created_by="x", suggested_name="Ahmed K")
    db.add(c)
    db.commit()
    return c


@pytest.fixture
def other(db, tenant):
    c = Contact(tenant_id=tenant.id, name="Ahmed Two", number="+971507654321", created_by="x")
    db.add(c)
    db.commit()
    return c


def base(tenant):
    return f"/api/tenants/{tenant.id}"


def test_contacts_view_only_can_list_not_edit(app, db, tenant, contact):
    c = client_for(app, db, tenant, "v@test.com", extra_caps=["contacts.view"])
    url = f"{base(tenant)}/contacts"
    assert c.get(url).status_code == 200
    assert c.post(url, json={"name": "Sara", "number": "050 111 2222"}, headers=H).status_code == 403
    assert c.put(f"{url}/{contact.id}", json={"name": "A", "number": "050 123 4567"}, headers=H).status_code == 403
    assert c.delete(f"{url}/{contact.id}", headers=H).status_code == 403


def test_contacts_edit_can_add_edit_answer_suggestion_not_delete_or_merge(app, db, tenant, contact, other):
    c = client_for(app, db, tenant, "e@test.com", extra_caps=["contacts.edit", "contacts.view"])
    url = f"{base(tenant)}/contacts"
    assert c.get(url).status_code == 200  # edit brings view
    assert c.post(url, json={"name": "Sara", "number": "050 111 2222"}, headers=H).status_code == 201
    assert c.put(f"{url}/{contact.id}", json={"name": "Ahmed", "number": "050 123 4567"}, headers=H).status_code == 200
    assert c.post(f"{url}/{contact.id}/suggestion", json={"accept": True}, headers=H).status_code == 200
    assert c.post(f"{url}/{contact.id}/merge", json={"other_id": other.id}, headers=H).status_code == 403
    assert c.delete(f"{url}/{contact.id}", headers=H).status_code == 403


def test_contacts_delete_can_merge_and_delete(app, db, tenant, contact, other):
    c = client_for(app, db, tenant, "d@test.com", extra_caps=["contacts.delete", "contacts.view"])
    url = f"{base(tenant)}/contacts"
    assert c.get(url).status_code == 200
    assert c.post(url, json={"name": "Sara", "number": "050 111 2222"}, headers=H).status_code == 403
    assert c.post(f"{url}/{contact.id}/merge", json={"other_id": other.id}, headers=H).status_code == 200
    assert c.delete(f"{url}/{contact.id}", headers=H).status_code == 204


@pytest.mark.parametrize("access", [{}, {"departments": ["billing"]}])
def test_contacts_caps_do_not_open_pins_or_caller_settings(app, db, tenant, access):
    """Also for a department-limited Manager: contacts access widens nothing else."""
    c = client_for(app, db, tenant, "m@test.com", extra_caps=ALL_THREE, **access)
    assert c.get(f"{base(tenant)}/contacts").status_code == 200
    assert c.put(f"{base(tenant)}/staff-pins", json={"name": "X", "pin": "2580"}, headers=H).status_code == 403
    assert c.delete(f"{base(tenant)}/staff-pins/X", headers=H).status_code == 403
    assert c.put(f"{base(tenant)}/caller-settings", headers=H, json={
        "recognise_callers": True, "recognise_days": 0, "save_caller_contacts": True,
        "country_code": "971"}).status_code == 403
    assert c.get(f"{base(tenant)}/caller-settings").status_code == 403


def test_dial_out_manage_alone_no_longer_opens_contacts(app, db, tenant):
    role = custom_role(db, tenant, "Dialler", Cap.DIAL_OUT_MANAGE)
    c = client_for(app, db, tenant, "dial@test.com", role)
    assert c.get(f"{base(tenant)}/contacts").status_code == 403
    assert c.get(f"{base(tenant)}/caller-settings").status_code == 200


def test_backfill_grants_contacts_to_custom_roles_with_dial_out(db, tenant):
    had = custom_role(db, tenant, "Had it", Cap.DIAL_OUT_MANAGE, Cap.CALLS_VIEW)
    without = custom_role(db, tenant, "Without", Cap.CALLS_VIEW)
    builtin_before = {r.key: list(r.caps) for r in roles.ensure_builtins(db).values()}
    contacts_caps_backfill.backfill(db)
    db.expire_all()
    assert sorted(db.get(Role, had.id).caps) == sorted(["calls.view", "dial_out.manage", *ALL_THREE])
    assert db.get(Role, without.id).caps == ["calls.view"]
    assert {r.key: list(r.caps) for r in roles.ensure_builtins(db).values()} == builtin_before
    event = db.scalars(select(AuditEvent).where(AuditEvent.action == "role.updated")).one()
    assert event.actor_id is None and event.tenant_id == tenant.id and event.target_id == str(had.id)
    assert "upgrade" in str(event.details)


def test_backfill_runs_once(db, tenant):
    role = custom_role(db, tenant, "Had it", Cap.DIAL_OUT_MANAGE)
    contacts_caps_backfill.backfill(db)
    assert db.get(SystemSetting, "contacts_caps_backfilled_v1") is not None
    role.caps = ["dial_out.manage"]
    db.commit()
    contacts_caps_backfill.backfill(db)
    db.expire_all()
    assert db.get(Role, role.id).caps == ["dial_out.manage"]
    assert db.scalars(select(AuditEvent).where(AuditEvent.action == "role.updated")).all().__len__() == 1


def test_role_save_adds_view_when_edit(owner_client, tenant):
    q = {"tenant_id": tenant.id}
    made = owner_client.post("/api/roles", params=q, headers=H, json={
        "name": "Editor", "description": "", "caps": ["contacts.edit"]})
    assert made.status_code == 201 and sorted(made.json()["caps"]) == ["contacts.edit", "contacts.view"]
    changed = owner_client.patch(f"/api/roles/{made.json()['id']}", params=q, headers=H,
                                 json={"caps": ["contacts.delete"]})
    assert changed.status_code == 200 and sorted(changed.json()["caps"]) == ["contacts.delete", "contacts.view"]
