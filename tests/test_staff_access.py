"""Manage staff directory (settings.staff): the staff list, its uploads and the tenant read, without PINs. Given to one
person as Extra access, held by Owners, Admins and Managers, and added once to custom roles that edit departments."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import AuditEvent, Role, StaffPin
from backend.permissions import BUILTIN_ROLES, CAP_INFO, PERSON_GRANTABLE, ROLE_CAPS, Access, Cap, RoleSpec, effective_caps
from backend.services import staff_pins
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


def test_only_those_who_manage_dialling_out_see_pins(app, db, tenant):
    tenant.staff_directory = [JOHN]
    db.commit()
    staff_pins.set_pin(db, tenant, "John Smith", "2580")
    db.commit()
    for role in ("owner", "admin"):
        c = client_for(app, db, tenant, f"{role}@test.com", role)
        assert c.get(url(tenant)).json()["staff_with_pin"] == ["John Smith"]
    manager = client_for(app, db, tenant, "manager@test.com", "manager")  # edits departments, not dialling out
    assert manager.get(url(tenant)).json()["staff_with_pin"] == []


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


def test_the_role_editor_can_tick_it(app, db, tenant):
    owner = client_for(app, db, tenant, "o2@test.com", "owner")
    made = owner.post("/api/roles", params={"tenant_id": tenant.id}, headers=H,
                      json={"name": "Front desk", "caps": ["settings.view", "settings.staff"]})
    assert made.status_code == 201, made.text
    assert "settings.staff" in made.json()["caps"]


SECRETS = ("pbx_host", "ami_username", "asterisk_trunk", "asterisk_context", "sip_extension", "ai_persona_prompt",
           "notification_email")


def test_a_staff_only_person_gets_the_staff_list_and_nothing_else(clerk, db, tenant):
    tenant.staff_directory = [JOHN]
    tenant.asterisk_trunk, tenant.asterisk_context, tenant.sip_extension = "trunk-a", "from-a", "8000"
    tenant.notification_email = "boss@example.com"
    tenant.department_extensions = {"sales": "1001"}
    tenant.department_options = {"sales": {"send_notes": True}}
    db.commit()
    got = clerk.get(url(tenant)).json()
    put = clerk.put(url(tenant), json={"staff_directory": [{**JOHN, "email": "j@example.com"}]}, headers=H)
    assert put.status_code == 200
    for body in (got, put.json()):
        for field in SECRETS:
            assert body[field] in ("", None), field
        assert body["department_options"] == {} and body["staff_with_pin"] == []
        assert body["department_extensions"] == {"sales": "1001"}
        assert body["id"] == tenant.id and body["staff_directory"][0]["name"] == "John Smith"
        assert body["ai_fallback_extension"] == "" and body["has_sip_password"] is False
    assert put.json()["staff_directory"][0]["email"] == "j@example.com"


def test_someone_with_settings_view_still_gets_everything(plain, app, db, tenant):
    manager = client_for(app, db, tenant, "m2@test.com", "manager")
    body = manager.get(url(tenant)).json()
    assert body["pbx_host"] == tenant.pbx_host and body["ai_persona_prompt"] == tenant.ai_persona_prompt


def test_a_staff_list_save_does_not_rewrite_asterisk(clerk, app, db, tenant, monkeypatch):
    calls = []
    monkeypatch.setattr("backend.routers.tenants.asterisk_config.sync", lambda *_a, **_k: calls.append(1))
    assert clerk.put(url(tenant), json={"staff_directory": [{**JOHN, "email": "a@example.com"}]}, headers=H).status_code == 200
    assert clerk.put(url(tenant), json={}, headers=H).status_code == 200
    assert calls == []
    owner = client_for(app, db, tenant, "o3@test.com", "owner")
    assert owner.put(url(tenant), json={"ring_seconds": 41}, headers=H).status_code == 200
    assert calls == [1]  # a real change still syncs


def test_pins_show_to_whoever_can_manage_them(app, db, tenant):
    tenant.staff_directory = [JOHN]
    db.commit()
    staff_pins.set_pin(db, tenant, "John Smith", "2580")
    db.commit()
    role = Role(tenant_id=tenant.id, name="Dialler", description="", is_builtin=False,
                caps=["settings.view", "dial_out.manage"])
    db.add(role)
    db.commit()
    c = client_for(app, db, tenant, "dialler@test.com", role)
    assert c.get(url(tenant)).json()["staff_with_pin"] == ["John Smith"]


def test_editing_departments_always_brings_the_staff_list(app, db, tenant):
    from backend.services import roles

    role = Role(tenant_id=tenant.id, name="Routing", description="", is_builtin=False,
                caps=["settings.view", "settings.departments"])  # stored before settings.staff existed
    db.add(role)
    db.commit()
    assert Cap.SETTINGS_STAFF in roles.spec(role).caps
    owner = client_for(app, db, tenant, "o4@test.com", "owner")
    made = owner.post("/api/roles", params={"tenant_id": tenant.id}, headers=H,
                      json={"name": "Routing 2", "caps": ["settings.view", "settings.departments"]})
    assert "settings.staff" in made.json()["caps"]
    c = client_for(app, db, tenant, "routing@test.com", role)
    assert c.put(url(tenant), json={"staff_directory": [{**JOHN, "email": "y@example.com"}]}, headers=H).status_code == 200
    other = [{**JOHN, "email": "x@example.com"}]
    limited = client_for(app, db, tenant, "routing2@test.com", role, departments=["support"])
    assert limited.put(url(tenant), json={"staff_directory": other}, headers=H).status_code == 403  # still narrowed
