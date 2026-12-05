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
