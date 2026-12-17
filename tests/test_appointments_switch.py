"""Appointments (#60): the bookings list needs appointments.view, and an operator can switch Appointments off for an
organisation. Off refuses every appointments route (operators too), gives calls no booking tools and refuses a booking
under way, but deletes nothing."""
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import Appointment, AuditEvent, CalendarConnection, Tenant
from backend.permissions import Cap
from backend.services.scope import APPOINTMENTS_OFF, resolve_scope
from tests.conftest import authenticate, make_member
from tests.test_calendar_booking import SECRET, _book, fake, ready  # noqa: F401  (fixtures)
from tests.test_tenants_router import NEW_TENANT

H = {"X-CSRF-Token": "test-csrf-token"}
OFF = "Appointments isn't turned on for this organisation."


def switch(db, tenant, on: bool) -> None:
    tenant.appointments_enabled = on
    db.commit()


def audit(db, action) -> AuditEvent | None:
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id.desc())).first()


def test_the_message_is_exact():
    assert APPOINTMENTS_OFF == OFF


def test_list_needs_appointments_view(db, tenant, app, manager_client):
    assert manager_client.get("/api/appointments").status_code == 403  # calls.view alone no longer opens it
    granted = make_member(db, tenant, "granted@test.com", "manager", extra_caps=["appointments.view"])
    assert authenticate(TestClient(app), granted).get("/api/appointments").status_code == 200


def test_manage_appointments_can_be_given_to_one_person(db, tenant, app, manager_client):
    """The booking settings are for Owners and Admins; an admin can give them to one named member, who also gets the
    bookings list. Everyone else with the same role stays without them."""
    path = f"/api/tenants/{tenant.id}/appointment-settings"
    assert manager_client.get(path).status_code == 403
    granted = make_member(db, tenant, "booking@test.com", "manager", extra_caps=["appointments.manage"])
    client = authenticate(TestClient(app), granted)
    assert client.get(path).status_code == 200
    assert client.get("/api/appointments").status_code == 200
    assert manager_client.get(path).status_code == 403


def test_receptionist_sees_the_bookings_not_the_booking_settings(db, tenant, app):
    rec = make_member(db, tenant, "front@test.com", "receptionist")
    client = authenticate(TestClient(app), rec)
    assert client.get("/api/appointments").status_code == 200
    assert client.get(f"/api/tenants/{tenant.id}/appointment-settings").status_code == 403
    assert client.get(f"/api/tenants/{tenant.id}/calendars").status_code == 403


@pytest.mark.parametrize("who", ["admin_client", "super_admin_client"])
def test_switch_off_refuses_with_message(request, db, tenant, who):
    client = request.getfixturevalue(who)
    switch(db, tenant, False)
    for path in ("/api/appointments", f"/api/tenants/{tenant.id}/calendars",
                 f"/api/tenants/{tenant.id}/appointment-settings"):
        resp = client.get(path, params={"tenant_id": tenant.id})
        assert (resp.status_code, resp.json()["detail"]) == (403, OFF), path


def test_the_all_organisations_operator_view_is_not_blocked(db, tenant, super_admin_client):
    switch(db, tenant, False)
    assert super_admin_client.get("/api/system/calendar-apps").status_code == 200


def test_switch_off_no_booking_config(client, db, tenant, ready):
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["booking"] is not None
    switch(db, tenant, False)
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["booking"] is None


def test_switch_off_mid_call_refuses_book(client, db, tenant, ready):
    url = f"/internal/appointments/{tenant.id}"
    start = client.post(f"{url}/slots", json={"type": "Consultation"}, headers=SECRET).json()["slots"][0]["start"]
    switch(db, tenant, False)
    body = {"call_uuid": "22222222-2222-2222-2222-222222222222", "type": "Consultation", "start": start,
            "caller_name": "Alice Wong", "caller_number": "+971501234567"}
    refused = client.post(f"{url}/book", json=body, headers=SECRET).json()
    assert refused["ok"] is False and refused["reason"] == "off"


async def test_switch_off_keeps_bookings_and_calendars(admin_client, db, tenant, ready, fake):
    await _book(db, tenant)
    switch(db, tenant, False)
    assert db.scalar(select(Appointment.id)) is not None and db.scalar(select(CalendarConnection.id)) is not None
    assert admin_client.get("/api/appointments", params={"tenant_id": tenant.id}).status_code == 403
    switch(db, tenant, True)
    assert admin_client.get("/api/appointments", params={"tenant_id": tenant.id, "when": "all"}).json()["total"] == 1
    assert len(admin_client.get(f"/api/tenants/{tenant.id}/calendars").json()["calendars"]) == 1


def test_the_scope_refuses_manage_too_as_the_oauth_finish_recheck_does(db, tenant, admin):
    switch(db, tenant, False)
    with pytest.raises(HTTPException) as caught:
        resolve_scope(db, admin, tenant.id).require(Cap.APPOINTMENTS_MANAGE)
    assert (caught.value.status_code, caught.value.detail) == (403, OFF)


def test_only_operators_change_switch(admin_client, super_admin_client, db, tenant):
    url = f"/api/tenants/{tenant.id}"
    assert admin_client.put(url, json={"appointments_enabled": False}, headers=H).status_code == 403
    assert super_admin_client.put(url, json={"appointments_enabled": False}, headers=H).status_code == 200
    db.refresh(tenant)
    assert tenant.appointments_enabled is False


def test_switch_change_audited(super_admin_client, db, tenant):
    super_admin_client.put(f"/api/tenants/{tenant.id}", json={"appointments_enabled": False}, headers=H)
    assert audit(db, "tenant.updated").details["changes"]["appointments_enabled"] == [True, False]


def test_platform_default_applies_to_new_org(super_admin_client, db):
    assert super_admin_client.put("/api/system/platform-defaults", json={"appointments_enabled": False},
                                  headers=H).status_code == 200
    made = super_admin_client.post("/api/tenants", json=NEW_TENANT, headers=H).json()
    assert made["appointments_enabled"] is False
    explicit = super_admin_client.post(
        "/api/tenants", json={**NEW_TENANT, "subdomain": "second", "appointments_enabled": True}, headers=H).json()
    assert explicit["appointments_enabled"] is True and db.get(Tenant, explicit["id"]).appointments_enabled is True


def test_a_new_org_has_appointments_by_default(super_admin_client):
    assert super_admin_client.post("/api/tenants", json=NEW_TENANT, headers=H).json()["appointments_enabled"] is True


def test_platform_defaults_operator_only_and_audited(admin_client, super_admin_client, db):
    assert admin_client.get("/api/system/platform-defaults").status_code == 403
    assert admin_client.put("/api/system/platform-defaults", json={"appointments_enabled": False},
                            headers=H).status_code == 403
    assert super_admin_client.get("/api/system/platform-defaults").json() == {"appointments_enabled": True}
    super_admin_client.put("/api/system/platform-defaults", json={"appointments_enabled": False}, headers=H)
    assert super_admin_client.get("/api/system/platform-defaults").json() == {"appointments_enabled": False}
    assert audit(db, "platform.defaults_updated").details == {"changes": {"appointments_enabled": [True, False]}}


def test_me_reports_appointments_enabled(admin_client, super_admin_client, db, tenant):
    assert admin_client.get("/auth/me").json()["active"]["appointments_enabled"] is True
    switch(db, tenant, False)
    me = admin_client.get("/auth/me").json()["active"]
    assert me["appointments_enabled"] is False
    assert not {"appointments.view", "appointments.manage"} & set(me["capabilities"])
    named = super_admin_client.get("/auth/me", params={"tenant_id": tenant.id}).json()["active"]
    assert named["appointments_enabled"] is False


# ------------------------------------------------------------------ the switch off never touches who may grant what


def members(tenant) -> str:
    return f"/api/tenants/{tenant.id}/members"


def test_switch_off_owner_still_manages_admins(owner_client, db, tenant, other_admin, staff, invites_on):
    switch(db, tenant, False)
    resp = owner_client.post(members(tenant), headers=H,
                             json={"email": "new.admin@example.com", "full_name": "Ana Kaya", "role": "admin"})
    assert resp.status_code == 201, resp.text
    assert owner_client.put(f"{members(tenant)}/{other_admin.id}", headers=H,
                            json={"extension": "201"}).status_code == 200
    assert owner_client.put(f"{members(tenant)}/{staff.id}", headers=H, json={"role": "admin"}).status_code == 200
    assert owner_client.delete(f"{members(tenant)}/{other_admin.id}", headers=H).status_code == 204
    roles_listed = owner_client.get("/api/roles", params={"tenant_id": tenant.id}).json()
    assert all(r["can_assign"] for r in roles_listed if r["key"] in ("owner", "admin"))


def test_switch_off_appointment_role_stays_editable(admin_client, db, tenant):
    from backend.models import Role

    role = Role(tenant_id=tenant.id, name="Bookings desk", description="", is_builtin=False,
                caps=["appointments.manage", "appointments.view", "calls.view"])
    db.add(role)
    db.commit()
    switch(db, tenant, False)
    q = {"tenant_id": tenant.id}
    resp = admin_client.patch(f"/api/roles/{role.id}", params=q, headers=H, json={"description": "Front desk"})
    assert resp.status_code == 200, resp.text
    assert {"appointments.manage", "appointments.view"} <= set(resp.json()["caps"])
    copy = admin_client.post(f"/api/roles/{role.id}/duplicate", params=q, headers=H)
    assert copy.status_code == 201, copy.text
    assert {"appointments.manage", "appointments.view"} <= set(copy.json()["caps"])


def test_switch_off_extras_still_given_and_taken(owner_client, db, tenant, staff):
    switch(db, tenant, False)
    url = f"{members(tenant)}/{staff.id}"
    resp = owner_client.put(url, headers=H, json={"extra_caps": ["appointments.view"]})
    assert resp.status_code == 200 and resp.json()["extra_caps"] == ["appointments.view"]
    resp = owner_client.put(url, headers=H, json={"extra_caps": []})
    assert resp.status_code == 200 and resp.json()["extra_caps"] == []


def test_switch_off_me_and_routes_still_refuse(app, owner_client, db, tenant, staff):
    switch(db, tenant, False)
    owner_me = owner_client.get("/auth/me").json()["active"]
    assert not {"appointments.view", "appointments.manage"} & set(owner_me["capabilities"])
    assert "members.change_role" in owner_me["capabilities"]
    for path in ("/api/appointments", f"/api/tenants/{tenant.id}/calendars",
                 f"/api/tenants/{tenant.id}/appointment-settings"):
        resp = owner_client.get(path, params={"tenant_id": tenant.id})
        assert (resp.status_code, resp.json()["detail"]) == (403, OFF), path


async def test_switch_off_cancel_refuses_and_deletes_nothing(db, tenant, ready, fake):
    from backend.services.calendar import booking
    from tests.test_calendar_booking import NOW

    appt, _ = await _book(db, tenant)
    assert len(fake.events) == 1
    switch(db, tenant, False)
    with pytest.raises(booking.BookingProblem) as refused:
        await booking.cancel(db, tenant, call_uuid="c", caller_id="+971501234567", number=None, name=None,
                             day="2026-11-17", at=None, now=NOW)
    assert refused.value.reason == "off"
    assert len(fake.events) == 1 and db.get(Appointment, appt.id).status != "cancelled"


def test_switch_off_mid_call_refuses_cancel(client, db, tenant, ready, fake):
    url = f"/internal/appointments/{tenant.id}"
    start = client.post(f"{url}/slots", json={"type": "Consultation"}, headers=SECRET).json()["slots"][0]["start"]
    body = {"call_uuid": "33333333-3333-3333-3333-333333333333", "type": "Consultation", "start": start,
            "caller_name": "Alice Wong", "caller_number": "+971501234567"}
    assert client.post(f"{url}/book", json=body, headers=SECRET).json()["ok"]
    assert len(fake.events) == 1
    switch(db, tenant, False)  # the call is still going
    refused = client.post(f"{url}/cancel", json={"call_uuid": body["call_uuid"], "caller_id": "+971501234567",
                                                 "day": start[:10]}, headers=SECRET).json()
    assert refused["ok"] is False and refused["reason"] == "off"
    assert len(fake.events) == 1
    assert db.scalar(select(Appointment.status)) != "cancelled"


@pytest.mark.parametrize("stored", [None, ["appointments_enabled"], "off", 3])
def test_platform_defaults_not_a_dict_falls_back(db, stored):
    from backend.models import SystemSetting
    from backend.services import platform_defaults

    db.add(SystemSetting(key=platform_defaults.KEY, value=stored))
    db.commit()
    assert platform_defaults.get(db) == platform_defaults.PlatformDefaults()


def test_platform_defaults_unchanged_put_is_not_audited(super_admin_client, db):
    def count() -> int:
        return len(db.scalars(select(AuditEvent).where(AuditEvent.action == "platform.defaults_updated")).all())

    assert super_admin_client.put("/api/system/platform-defaults", json={"appointments_enabled": True},
                                  headers=H).status_code == 200
    assert count() == 0
    super_admin_client.put("/api/system/platform-defaults", json={"appointments_enabled": False}, headers=H)
    assert count() == 1
    super_admin_client.put("/api/system/platform-defaults", json={"appointments_enabled": False}, headers=H)
    assert count() == 1
