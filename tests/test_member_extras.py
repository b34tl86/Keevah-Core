"""Per-person extra permissions (#60, #61): an admin gives one member Contacts or Appointments access without changing
their role. Extras join the role's permissions in effective_caps; only PERSON_GRANTABLE may be given; contacts edit or
delete always brings view; full-access roles store none; and nobody adds or removes an extra they don't hold."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import AuditEvent, MemberRole, Membership, Role, User
from backend.permissions import (
    BUILTIN_ROLES,
    PERSON_GRANTABLE,
    ROLE_CAPS,
    Access,
    Cap,
    RoleSpec,
    effective_caps,
)
from tests.conftest import authenticate, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
ALL_GRANTABLE = ["appointments.manage", "appointments.view", "branding.manage", "calls.meetings", "calls.meetings_outside", "calls.resend_email", "contacts.delete",
                 "contacts.edit", "contacts.view", "guide.ask", "guide.view", "settings.sharing",
                 "settings.staff"]  # all the grantable ones


def membership(db, user, tenant) -> Membership:
    db.expire_all()
    return db.scalar(select(Membership).where(Membership.user_id == user.id, Membership.tenant_id == tenant.id))


def last_audit(db, action) -> AuditEvent:
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id.desc())).first()


def target(tenant, user) -> str:
    return f"/api/tenants/{tenant.id}/members/{user.id}"


@pytest.fixture
def near_admin(db, tenant):
    """A custom role holding everything except the Appointments permissions (managing includes viewing): manages people, but can't give Appointments."""
    role = Role(tenant_id=tenant.id, name="Office lead", description="", is_builtin=False,
                caps=sorted(c.value for c in Cap if c not in (Cap.APPOINTMENTS_VIEW, Cap.APPOINTMENTS_MANAGE)))
    db.add(role)
    db.commit()
    return make_member(db, tenant, "office.lead@test.com", role)


@pytest.fixture
def near_admin_client(app, near_admin):
    return authenticate(TestClient(app), near_admin)


def test_extra_caps_join_effective_caps(db, tenant):
    staff = RoleSpec(id=None, key="staff", name="Staff", caps=ROLE_CAPS["staff"])
    caps = effective_caps(staff, Access(False, False, frozenset({"support"}),
                                        frozenset({Cap.CONTACTS_VIEW, Cap.APPOINTMENTS_VIEW})))
    assert {Cap.CONTACTS_VIEW, Cap.APPOINTMENTS_VIEW} <= caps  # the switches never take extras away
    assert Cap.CALLS_TRANSCRIPTS not in caps and Cap.CALLS_EXPORT not in caps
    # Only the grantable four ever join, whatever a stored row says.
    assert Cap.DIAL_OUT_MANAGE not in effective_caps(staff, Access(True, True, None, frozenset({Cap.DIAL_OUT_MANAGE})))
    m = make_member(db, tenant, "s@test.com", MemberRole.staff,
                    extra_caps=["contacts.view", "dial_out.manage", "nonsense"]).memberships[0]
    assert m.access.extra_caps == frozenset({Cap.CONTACTS_VIEW})


@pytest.mark.parametrize("name", ["calls.export", "dial_out.manage", "nonsense"])
def test_extra_outside_grantable_is_422(owner_client, db, tenant, staff, name):
    resp = owner_client.put(target(tenant, staff), headers=H, json={"extra_caps": [name]})
    assert resp.status_code == 422
    assert membership(db, staff, tenant).extra_caps == []


def test_edit_implies_view(owner_client, db, tenant, staff):
    resp = owner_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["contacts.edit"]})
    assert resp.status_code == 200 and resp.json()["extra_caps"] == ["contacts.edit", "contacts.view"]
    assert membership(db, staff, tenant).extra_caps == ["contacts.edit", "contacts.view"]
    resp = owner_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["contacts.delete"]})
    assert resp.json()["extra_caps"] == ["contacts.delete", "contacts.view"]


def test_actor_cannot_grant_what_they_lack(near_admin_client, db, tenant, staff):
    resp = near_admin_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["appointments.view"]})
    assert resp.status_code == 403
    assert membership(db, staff, tenant).extra_caps == []
    # Contacts they hold, so that's fine.
    resp = near_admin_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["contacts.view"]})
    assert resp.status_code == 200 and resp.json()["extra_caps"] == ["contacts.view"]
    # Someone else gave Appointments: the lead can't take it away either, and it stays.
    m = membership(db, staff, tenant)
    m.extra_caps = ["appointments.view", "contacts.view"]
    db.commit()
    resp = near_admin_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["contacts.view"]})
    assert resp.status_code == 403
    assert membership(db, staff, tenant).extra_caps == ["appointments.view", "contacts.view"]
    # Changing something else leaves the extra they don't hold alone.
    resp = near_admin_client.put(target(tenant, staff), headers=H, json={"can_export": True})
    assert resp.status_code == 200
    assert membership(db, staff, tenant).extra_caps == ["appointments.view", "contacts.view"]


def test_actor_cannot_invite_with_what_they_lack(near_admin_client, db, tenant, invites_on):
    body = {"email": "new@example.com", "full_name": "Ana Kaya", "role": "staff"}
    resp = near_admin_client.post(f"/api/tenants/{tenant.id}/members", headers=H,
                                  json={**body, "extra_caps": ["appointments.view"]})
    assert resp.status_code == 403
    resp = near_admin_client.post(f"/api/tenants/{tenant.id}/members", headers=H,
                                  json={**body, "extra_caps": ["contacts.edit"]})
    assert resp.status_code == 201 and resp.json()["extra_caps"] == ["contacts.edit", "contacts.view"]
    event = last_audit(db, "user.invited")
    assert event.details["access"]["extra_caps"] == ["contacts.edit", "contacts.view"]


def test_invite_with_a_name_outside_grantable_is_422(owner_client, tenant, invites_on):
    resp = owner_client.post(f"/api/tenants/{tenant.id}/members", headers=H,
                             json={"email": "new@example.com", "full_name": "Ana Kaya", "role": "staff",
                                   "extra_caps": ["calls.export"]})
    assert resp.status_code == 422


def test_full_access_role_stores_no_extras(owner_client, db, tenant, other_admin):
    resp = owner_client.put(target(tenant, other_admin), headers=H, json={"extra_caps": ["contacts.view"]})
    assert resp.status_code == 200 and resp.json()["extra_caps"] == []
    assert membership(db, other_admin, tenant).extra_caps == []


def test_role_change_to_admin_clears_extras(owner_client, db, tenant, staff):
    owner_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["appointments.view", "contacts.view"]})
    resp = owner_client.put(target(tenant, staff), headers=H, json={"role": "admin"})
    assert resp.status_code == 200 and resp.json()["extra_caps"] == []
    assert membership(db, staff, tenant).extra_caps == []
    # Back to a limited role: the old extras don't come back.
    resp = owner_client.put(target(tenant, staff), headers=H, json={"role": "staff"})
    assert resp.status_code == 200 and resp.json()["extra_caps"] == []
    assert "contacts.view" not in resp.json()["capabilities"]


def test_extras_change_is_audited(owner_client, db, tenant, staff):
    owner_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["contacts.view"]})
    event = last_audit(db, "user.access_changed")
    assert event.details["changes"]["extra_caps"] == [[], ["contacts.view"]]
    assert event.details["email"] == staff.email
    # Sending the same again changes nothing and records nothing.
    count = len(db.scalars(select(AuditEvent).where(AuditEvent.action == "user.access_changed")).all())
    owner_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["contacts.view"]})
    assert len(db.scalars(select(AuditEvent).where(AuditEvent.action == "user.access_changed")).all()) == count


def test_operator_can_grant_everything(super_admin_client, db, tenant, staff):
    assert sorted(c.value for c in PERSON_GRANTABLE) == ALL_GRANTABLE
    resp = super_admin_client.put(target(tenant, staff), headers=H, json={"extra_caps": ALL_GRANTABLE})
    assert resp.status_code == 200 and resp.json()["extra_caps"] == ALL_GRANTABLE
    assert set(ALL_GRANTABLE) <= set(resp.json()["capabilities"])
    assert membership(db, staff, tenant).extra_caps == ALL_GRANTABLE


def test_change_applies_on_next_request(app, owner_client, db, tenant, staff):
    person = authenticate(TestClient(app), staff)
    assert "appointments.view" not in person.get("/auth/me").json()["active"]["capabilities"]
    owner_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["appointments.view"]})
    assert "appointments.view" in person.get("/auth/me").json()["active"]["capabilities"]
    owner_client.put(target(tenant, staff), headers=H, json={"extra_caps": []})
    assert "appointments.view" not in person.get("/auth/me").json()["active"]["capabilities"]


def test_the_member_list_shows_extras(owner_client, db, tenant, staff):
    owner_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["appointments.view"]})
    people = {p["email"]: p for p in owner_client.get(f"/api/tenants/{tenant.id}/members").json()}
    assert people[staff.email]["extra_caps"] == ["appointments.view"]
    assert people["owner@test.com"]["extra_caps"] == []


def test_meeting_caps_are_grantable_extras(owner_client, db, tenant, staff):
    resp = owner_client.put(target(tenant, staff), headers=H, json={"extra_caps": ["calls.meetings_outside"]})
    assert resp.status_code == 200
    assert resp.json()["extra_caps"] == ["calls.meetings", "calls.meetings_outside"]
    assert {"calls.meetings", "calls.meetings_outside"} <= set(resp.json()["capabilities"])


def test_built_ins_get_none_of_the_extras_but_help_meetings_contacts_for_the_front_desk_and_the_staff_list_for_managers():
    help_caps = {Cap.GUIDE_VIEW, Cap.GUIDE_ASK}  # every built-in role holds both help caps
    assert ROLE_CAPS["staff"] & set(PERSON_GRANTABLE) == help_caps, "staff"
    assert ROLE_CAPS["receptionist"] & set(PERSON_GRANTABLE) == help_caps | {
        Cap.CALLS_MEETINGS, Cap.CONTACTS_VIEW, Cap.APPOINTMENTS_VIEW}, "receptionist"
    assert ROLE_CAPS["manager"] & set(PERSON_GRANTABLE) == help_caps | {
        Cap.SETTINGS_STAFF, Cap.CALLS_MEETINGS, Cap.CALLS_MEETINGS_OUTSIDE}, "manager"
    assert BUILTIN_ROLES["admin"].caps >= set(PERSON_GRANTABLE) <= BUILTIN_ROLES["owner"].caps


def test_resending_an_extra_you_dont_hold_unchanged_is_fine(app, db, tenant, staff):
    """The dashboard sends the whole list on save: an admin without contacts.delete may add contacts.edit to someone
    who already has contacts.delete, as long as the delete stays as it was."""
    role = Role(tenant_id=tenant.id, name="No deleting", description="", is_builtin=False,
                caps=sorted(c.value for c in Cap if c != Cap.CONTACTS_DELETE))
    db.add(role)
    db.commit()
    actor = authenticate(TestClient(app), make_member(db, tenant, "nodelete@test.com", role))
    m = membership(db, staff, tenant)
    m.extra_caps = ["contacts.delete", "contacts.view"]
    db.commit()
    resp = actor.put(target(tenant, staff), headers=H, json={"extra_caps": ["contacts.delete", "contacts.view"]})
    assert resp.status_code == 200
    resp = actor.put(target(tenant, staff), headers=H,
                     json={"extra_caps": ["contacts.delete", "contacts.edit", "contacts.view"], "can_export": True})
    assert resp.status_code == 200 and resp.json()["extra_caps"] == ["contacts.delete", "contacts.edit", "contacts.view"]
    resp = actor.put(target(tenant, staff), headers=H, json={"extra_caps": ["contacts.edit", "contacts.view"]})
    assert resp.status_code == 403 and "Merge and delete contacts" in resp.json()["detail"]
    assert "contacts.delete" in membership(db, staff, tenant).extra_caps


def test_invite_with_extras_needs_change_role(app, db, tenant, invites_on):
    """Spec: only the people who can change access may give extras, inviting included. Inviting without extras
    stays open to anyone who may invite."""
    role = Role(tenant_id=tenant.id, name="Inviter", description="", is_builtin=False,
                caps=sorted(c.value for c in Cap if c != Cap.MEMBERS_CHANGE_ROLE))
    db.add(role)
    db.commit()
    inviter = authenticate(TestClient(app), make_member(db, tenant, "inviter@test.com", role))
    body = {"email": "new@example.com", "full_name": "Ana Kaya", "role": "staff"}
    resp = inviter.post(f"/api/tenants/{tenant.id}/members", headers=H, json={**body, "extra_caps": ["contacts.view"]})
    assert resp.status_code == 403
    assert db.scalar(select(User).where(User.email == "new@example.com")) is None
    resp = inviter.post(f"/api/tenants/{tenant.id}/members", headers=H, json={**body, "extra_caps": []})
    assert resp.status_code == 201, resp.text


def test_operator_invites_with_extras(super_admin_client, tenant, invites_on):
    resp = super_admin_client.post(f"/api/tenants/{tenant.id}/members", headers=H,
                                   json={"email": "new@example.com", "full_name": "Ana Kaya", "role": "staff",
                                         "extra_caps": ["appointments.view"]})
    assert resp.status_code == 201 and resp.json()["extra_caps"] == ["appointments.view"]
