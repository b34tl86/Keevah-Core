"""Server status on the dashboard: the whole platform for the super admin; for client staff, only when their
organisation's switch is on, scoped to them, and without technical detail."""
import asyncio
from datetime import datetime

import pytest

from backend.models import AuditEvent
from backend.services import dashboard_status, system_status
from tests.conftest import make_call_log, make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}
CLIENT_CHECKS = {"telephony", "asterisk_ami", "ai_problems", "email"}


@pytest.fixture(autouse=True)
def _fresh_asterisk_cache():
    dashboard_status.reset_asterisk_cache()
    yield
    dashboard_status.reset_asterisk_cache()


def _switch(super_admin_client, tenant, on=True):
    resp = super_admin_client.put(f"/api/tenants/{tenant.id}", json={"show_server_status": on}, headers=H)
    assert resp.status_code == 200, resp.text
    assert resp.json()["show_server_status"] is on


def _names(panel):
    return {item["name"] for item in panel["items"]}


def test_the_super_admin_sees_every_check_with_details(super_admin_client):
    body = super_admin_client.get("/api/dashboard/status").json()
    assert {"database", "disk", "telephony", "asterisk_ami", "ai_problems", "email", "failed_ingest",
            "whisper_dir"} <= _names(body)
    assert all(item["detail"] for item in body["items"])
    assert body["checked_at"]


def test_client_staff_need_the_switch(admin_client, super_admin_client, tenant):
    refused = admin_client.get("/api/dashboard/status")
    assert refused.status_code == 403 and refused.json()["detail"] == "Server status isn't shown for your organisation"
    _switch(super_admin_client, tenant)
    body = admin_client.get("/api/dashboard/status").json()
    assert _names(body) == CLIENT_CHECKS
    for item in body["items"]:
        detail = item["detail"] or ""
        assert "127.0.0.1" not in detail and "4573" not in detail and "5038" not in detail
        assert "gemini" not in detail.lower() and "logs/" not in detail
    assert {i["name"]: i["detail"] for i in body["items"]}["telephony"] is None


def test_client_staff_see_the_phone_exchange_in_plain_words(admin_client, super_admin_client, tenant):
    _switch(super_admin_client, tenant)
    labels = {i["name"]: i["label"] for i in admin_client.get("/api/dashboard/status").json()["items"]}
    assert labels["asterisk_ami"] == "Phone exchange"
    assert not any("asterisk" in label.lower() for label in labels.values())


def test_viewers_see_it_too_when_switched_on(viewer_client, super_admin_client, tenant):
    _switch(super_admin_client, tenant)
    assert viewer_client.get("/api/dashboard/status").status_code == 200


def test_client_staff_only_see_their_own_problems(admin_client, super_admin_client, db, tenant):
    other = make_tenant(db, name="Other Co", subdomain="other")
    make_call_log(db, other, started_at=datetime.now(), end_reason="connect_failed")
    db.add(AuditEvent(action="call_logs.email_failed", outcome="failure", tenant_id=other.id, details={}))
    db.commit()
    _switch(super_admin_client, tenant)
    items = {i["name"]: i for i in admin_client.get("/api/dashboard/status").json()["items"]}
    assert items["ai_problems"]["status"] == "ok"
    assert items["email"]["status"] == "not_configured"  # no recipient of its own
    platform = {i["name"]: i for i in super_admin_client.get("/api/dashboard/status").json()["items"]}
    assert platform["ai_problems"]["status"] == "warning" and platform["email"]["status"] == "warning"


def test_an_organisations_own_problems_show(admin_client, super_admin_client, db, tenant):
    make_call_log(db, tenant, started_at=datetime.now(), end_reason="bridge_closed")
    _switch(super_admin_client, tenant)
    items = {i["name"]: i for i in admin_client.get("/api/dashboard/status").json()["items"]}
    assert items["ai_problems"]["status"] == "warning" and "1 call" in items["ai_problems"]["detail"]


def test_admins_cannot_turn_the_switch_on(admin_client, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"show_server_status": True}, headers=H)
    assert resp.status_code == 403 and "server status" in resp.json()["detail"]


def test_the_asterisk_check_runs_at_most_once_a_minute(db, monkeypatch):
    calls = []

    async def counted():
        calls.append(1)
        return [system_status.Check("asterisk_ami", "Local Asterisk manager", "ok", "Logged in")]

    monkeypatch.setattr(system_status, "check_asterisk", counted)
    asyncio.run(dashboard_status.platform_status(db))
    asyncio.run(dashboard_status.platform_status(db))
    assert len(calls) == 1


def test_the_dashboard_says_whether_the_panel_is_shown(admin_client, super_admin_client, tenant):
    assert admin_client.get("/api/dashboard").json()["server_status_visible"] is False
    _switch(super_admin_client, tenant)
    assert admin_client.get("/api/dashboard").json()["server_status_visible"] is True
    _switch(super_admin_client, tenant, on=False)
    assert admin_client.get("/api/dashboard").json()["server_status_visible"] is False
