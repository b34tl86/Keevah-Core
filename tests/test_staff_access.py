"""Manage staff directory (settings.staff): the staff list, its uploads and the tenant read, without PINs. Given to one
person as Extra access, held by Owners, Admins and Managers, and added once to custom roles that edit departments."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import AuditEvent, Role, StaffPin, SystemSetting
from backend.permissions import BUILTIN_ROLES, CAP_INFO, PERSON_GRANTABLE, ROLE_CAPS, Access, Cap, RoleSpec, effective_caps
from backend.services import staff_caps_backfill, staff_pins
from tests.conftest import authenticate, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
JOHN = {"name": "John Smith", "extension": "1023", "department": None}


def client_for(app, db, tenant, email, role="receptionist", **access):
    return authenticate(TestClient(app), make_member(db, tenant, email, role, **access))


@pytest.fixture
def clerk(app, db, tenant):
    return client_for(app, db, tenant, "clerk@test.com", extra_caps=["settings.staff"])


@pytest.fixture
def plain(app, db, tenant):
    return client_for(app, db, tenant, "plain@test.com")


def url(tenant, rest=""):
    return f"/api/tenants/{tenant.id}{rest}"


def test_the_capability_is_explained_and_grantable():
    assert Cap.SETTINGS_STAFF == "settings.staff"
    info = CAP_INFO[Cap.SETTINGS_STAFF]
    assert (info.group, info.label) == ("Reception", "Manage staff directory")
    assert info.explanation == ("See and edit the staff list (names, extensions, departments and email addresses). "
                                "Not dial-out PINs.")
    assert Cap.SETTINGS_STAFF in PERSON_GRANTABLE


def test_role_defaults():
    for key in ("owner", "admin", "manager"):
        assert Cap.SETTINGS_STAFF in ROLE_CAPS[key]
    for key in ("receptionist", "staff"):
        assert Cap.SETTINGS_STAFF not in ROLE_CAPS[key]


def test_a_department_limit_narrows_the_role_but_never_the_extra():
    manager = RoleSpec(None, "manager", "Manager", BUILTIN_ROLES["manager"].caps)
    assert Cap.SETTINGS_STAFF not in effective_caps(manager, Access(True, True, frozenset({"support"})))
    desk = RoleSpec(None, "receptionist", "Receptionist", BUILTIN_ROLES["receptionist"].caps)
    held = effective_caps(desk, Access(True, False, frozenset({"support"}), frozenset({Cap.SETTINGS_STAFF})))
    assert Cap.SETTINGS_STAFF in held


def test_a_receptionist_with_the_extra_reads_and_edits_the_staff_list(clerk, db, tenant):
    assert clerk.get(url(tenant)).status_code == 200
    body = {"staff_directory": [{**JOHN, "email": "john@example.com"}]}
    assert clerk.put(url(tenant), json=body, headers=H).status_code == 200
    db.expire_all()
    db.refresh(tenant)
    assert tenant.staff_directory[0]["email"] == "john@example.com"
    assert db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.updated")).first() is not None


def test_but_not_departments_or_the_matching_options(clerk, tenant):
    assert clerk.put(url(tenant), json={"department_extensions": {"billing": "1001"}}, headers=H).status_code == 403
    assert clerk.put(url(tenant), json={"staff_extension_length": 4}, headers=H).status_code == 403
    assert clerk.put(url(tenant), json={"staff_strip_prefixes": ["9"]}, headers=H).status_code == 403
    assert clerk.put(url(tenant), json={"staff_match_caller_name": True}, headers=H).status_code == 403
    assert clerk.put(url(tenant), json={"ring_seconds": 40}, headers=H).status_code == 403


def test_a_receptionist_without_it_cannot_read_or_edit_staff(plain, tenant):
    assert plain.get(url(tenant)).status_code == 403
    assert plain.put(url(tenant), json={"staff_directory": [JOHN]}, headers=H).status_code == 403


def test_no_pins_for_the_staff_only_person(clerk, db, tenant):
    tenant.staff_directory = [JOHN]
    db.commit()
    staff_pins.set_pin(db, tenant, "John Smith", "2580")
    db.commit()
    assert clerk.get(url(tenant)).json()["staff_with_pin"] == []
    assert clerk.put(url(tenant, "/staff-pins"), json={"name": "John Smith", "pin": "9753"},
                     headers=H).status_code == 403
    assert clerk.delete(url(tenant, "/staff-pins/John%20Smith"), headers=H).status_code == 403
    assert db.query(StaffPin).count() == 1
    put = clerk.put(url(tenant), json={"staff_directory": [{**JOHN, "email": "j@example.com"}]}, headers=H)
    assert put.status_code == 200 and put.json()["staff_with_pin"] == []


def test_managers_and_owners_still_see_pins(app, db, tenant):
    tenant.staff_directory = [JOHN]
    db.commit()
    staff_pins.set_pin(db, tenant, "John Smith", "2580")
    db.commit()
    for role in ("manager", "owner", "admin"):
        c = client_for(app, db, tenant, f"{role}@test.com", role)
        assert c.get(url(tenant)).json()["staff_with_pin"] == ["John Smith"]


def test_staff_uploads_for_the_extra_but_not_departments(clerk, plain, tenant):
    csv = b"Name,Extension,Department,Email\nSam Lee,1024,,sam@example.com\n"
    for rest in ("preview", "apply"):
        r = clerk.post(url(tenant, f"/imports/staff/{rest}"), headers=H, files={"file": ("s.csv", csv, "text/csv")},
                       data={"mode": "add"} if rest == "apply" else {})
        assert r.status_code == 200, r.text
    assert clerk.get(url(tenant, "/imports/staff/template")).status_code == 200
    assert clerk.get(url(tenant, "/imports/staff/current")).status_code == 200
    assert clerk.get(url(tenant, "/imports/departments/template")).status_code == 403
    assert clerk.post(url(tenant, "/imports/departments/preview"), headers=H,
                      files={"file": ("d.csv", b"Department,Extension\n", "text/csv")}).status_code == 403
    assert plain.get(url(tenant, "/imports/staff/template")).status_code == 403


def role_caps(db, name):
    db.expire_all()
    return set(db.scalars(select(Role).where(Role.name == name)).one().caps)


def test_the_upgrade_gives_custom_roles_that_edit_departments_the_staff_cap_once(db, tenant):
    for name, caps in (("Dept editors", [Cap.SETTINGS_VIEW, Cap.SETTINGS_DEPARTMENTS]),
                       ("Viewers", [Cap.SETTINGS_VIEW]), ("Has it", [Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_STAFF])):
        db.add(Role(tenant_id=tenant.id, name=name, description="", caps=sorted(c.value for c in caps),
                    is_builtin=False))
    db.commit()
    staff_caps_backfill.backfill(db)
    assert "settings.staff" in role_caps(db, "Dept editors")
    assert "settings.staff" not in role_caps(db, "Viewers")
    audit = db.scalars(select(AuditEvent).where(AuditEvent.action == "role.updated")).all()
    assert len(audit) == 1 and audit[0].details["name"] == "Dept editors"
    assert db.get(SystemSetting, staff_caps_backfill.FLAG) is not None
    db.scalars(select(Role).where(Role.name == "Dept editors")).one().caps = ["settings.departments"]
    db.commit()
    staff_caps_backfill.backfill(db)  # once only: a role edited afterwards stays as edited
    assert "settings.staff" not in role_caps(db, "Dept editors")


def test_the_role_editor_can_tick_it(app, db, tenant):
    owner = client_for(app, db, tenant, "o2@test.com", "owner")
    made = owner.post("/api/roles", params={"tenant_id": tenant.id}, headers=H,
                      json={"name": "Front desk", "caps": ["settings.view", "settings.staff"]})
    assert made.status_code == 201, made.text
    assert "settings.staff" in made.json()["caps"]
