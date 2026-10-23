import asyncio
import json
from datetime import timedelta

import pytest

from backend.database import utcnow
from fastapi.testclient import TestClient

from backend.models import Disposition
from backend.routers.dashboard import session_checker, sse_events
from backend.services.live_calls import LiveCallRegistry, registry
from tests.conftest import csrf_headers, login, make_call_log, make_tenant


@pytest.fixture(autouse=True)
def _clear_registry():
    registry.clear()
    yield
    registry.clear()


def test_dashboard_redirects_unauthenticated(client):
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=/"


def test_dashboard_renders_kpis_and_recent_calls(admin_client, db, tenant):
    make_call_log(db, tenant, caller_name="Recent Caller", started_at=utcnow())
    resp = admin_client.get("/")
    assert resp.status_code == 200
    for label in ("Calls today", "Active now", "Avg duration", "Transfer rate", "Recent Caller"):
        assert label in resp.text


def test_dashboard_escapes_caller_supplied_text(admin_client, db, tenant):
    make_call_log(db, tenant, caller_name="<script>alert(1)</script>", started_at=utcnow())
    text = admin_client.get("/").text
    assert "<script>alert(1)</script>" not in text
    assert "&lt;script&gt;" in text


def test_metrics_endpoint_scoped_to_tenant(admin_client, db, tenant):
    now = utcnow()
    make_call_log(db, tenant, started_at=now, duration_seconds=60)
    make_call_log(db, tenant, started_at=now, duration_seconds=120, disposition=Disposition.transferred)
    make_call_log(db, tenant, started_at=now - timedelta(days=3))
    make_call_log(db, make_tenant(db, "Other", "other"), started_at=now)
    registry.upsert("4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60", tenant.id, status="in_progress")
    body = admin_client.get("/api/metrics").json()
    assert body == {"calls_today": 2, "active_calls": 1, "avg_duration_seconds": 90, "transfer_rate": 0.5}


def test_metrics_with_no_calls(admin_client):
    assert admin_client.get("/api/metrics").json()["transfer_rate"] == 0.0


def test_live_calls_scoped_to_tenant(admin_client, super_admin_client, db, tenant):
    other = make_tenant(db, "Other", "other")
    registry.upsert("11111111-1111-1111-1111-111111111111", tenant.id, caller_id="+1")
    registry.upsert("22222222-2222-2222-2222-222222222222", other.id, caller_id="+2")
    assert [c["caller_id"] for c in admin_client.get("/api/live-calls").json()] == ["+1"]
    assert len(super_admin_client.get("/api/live-calls").json()) == 2


def test_sse_requires_authentication(client):
    assert client.get("/api/events/calls").status_code == 401


async def test_sse_events_snapshot_then_scoped_updates_then_keepalive():
    reg = LiveCallRegistry()
    reg.upsert("11111111-1111-1111-1111-111111111111", 1, caller_id="+1")
    reg.upsert("22222222-2222-2222-2222-222222222222", 2, caller_id="+2")

    async def never_disconnected() -> bool:
        return False

    stream = sse_events(reg, 1, never_disconnected, keepalive_seconds=0.05)
    first = await anext(stream)
    assert first.startswith("event: snapshot\n")
    assert [c["caller_id"] for c in json.loads(first.split("data: ", 1)[1])["calls"]] == ["+1"]

    reg.upsert("22222222-2222-2222-2222-222222222222", 2, status="in_progress")  # other tenant
    reg.upsert("11111111-1111-1111-1111-111111111111", 1, status="transferring")
    second = await anext(stream)
    assert second.startswith("event: call_update\n") and "transferring" in second

    assert (await anext(stream)).startswith(":")  # keepalive comment
    await stream.aclose()
    assert reg.active(None) and not reg._subs


async def test_sse_stream_ends_once_the_session_is_no_longer_valid():
    """Review I7: an open dashboard must stop receiving caller data after logout/deprovisioning."""
    reg = LiveCallRegistry()
    verdicts = iter([True, False])

    async def never_disconnected() -> bool:
        return False

    async def still_authorized() -> bool:
        return next(verdicts)

    stream = sse_events(reg, 1, never_disconnected, keepalive_seconds=0.02, still_authorized=still_authorized)
    assert (await anext(stream)).startswith("event: snapshot")
    assert (await anext(stream)).startswith(":")  # first keepalive: still signed in
    with pytest.raises(StopAsyncIteration):
        await anext(stream)  # second check fails: stream closes
    assert not reg._subs


async def test_session_checker_turns_false_after_logout(app, admin):
    client = TestClient(app)
    login(client, admin.email)
    check = session_checker(app, client.cookies.get("access_token"))
    assert await check() is True
    client.post("/auth/logout", headers=csrf_headers(client))
    assert await check() is False


async def test_registry_fans_out_only_to_matching_tenant():
    reg = LiveCallRegistry()
    tenant_sub = reg.subscribe(1)
    other_sub = reg.subscribe(2)
    all_sub = reg.subscribe(None)
    reg.upsert("11111111-1111-1111-1111-111111111111", 1, status="in_progress")
    await asyncio.sleep(0)
    assert tenant_sub.queue.qsize() == 1
    assert other_sub.queue.qsize() == 0
    assert all_sub.queue.qsize() == 1


def test_call_logs_page_renders_server_side_with_search(viewer_client, db, tenant):
    make_call_log(db, tenant, caller_name="Alice Match")
    make_call_log(db, tenant, caller_name="Bob Other")
    text = viewer_client.get("/call-logs?q=alice").text
    assert "Alice Match" in text and "Bob Other" not in text
    assert "/api/call-logs/export" not in text  # viewers cannot export


def test_call_logs_search_form_tolerates_blank_fields(viewer_client, db, tenant):
    # A browser submits every form field, empty ones included.
    make_call_log(db, tenant, caller_name="Alice Match")
    make_call_log(db, tenant, caller_name="Bob Other")
    blank = "disposition=&date_from=&date_to=&caller_id=&caller_name=&caller_company=&reference_number=&tenant_id="
    resp = viewer_client.get(f"/call-logs?q=alice&{blank}")
    assert resp.status_code == 200
    assert "Alice Match" in resp.text and "Bob Other" not in resp.text
    assert viewer_client.get(f"/api/call-logs?{blank}").json()["total"] == 2


def test_call_logs_invalid_date_still_rejected(viewer_client):
    assert viewer_client.get("/api/call-logs?date_from=not-a-date").status_code == 422


def test_call_logs_page_shows_export_for_admin(admin_client):
    assert "/api/call-logs/export" in admin_client.get("/call-logs").text


@pytest.mark.parametrize("path", ["/users", "/settings"])
def test_admin_pages_forbidden_for_viewer(viewer_client, path):
    resp = viewer_client.get(path)
    assert resp.status_code == 403
    assert "permission" in resp.text.lower()


def test_settings_page_shows_own_tenant_without_secret(admin_client, db, tenant):
    tenant.ami_password_enc = "gAAAA-ciphertext-marker"
    db.commit()
    text = admin_client.get("/settings").text
    assert "You are a receptionist." in text
    assert "gAAAA-ciphertext-marker" not in text


@pytest.mark.parametrize("path", ["/settings", "/users"])
def test_form_field_attributes_render_unescaped(admin_client, path):
    text = admin_client.get(path).text
    assert "&#34;" not in text  # escaped quotes inside a tag break every attribute after them
    assert 'maxlength="200"' in text


def test_super_admin_settings_requires_tenant(super_admin_client, tenant):
    resp = super_admin_client.get("/settings", follow_redirects=False)
    assert resp.status_code == 303 and resp.headers["location"] == "/tenants"
    assert super_admin_client.get(f"/settings?tenant_id={tenant.id}").status_code == 200


def test_tenants_page_super_admin_only(super_admin_client, admin_client, tenant):
    assert "Test Corp" in super_admin_client.get("/tenants").text
    assert admin_client.get("/tenants").status_code == 403


def test_users_page_lists_tenant_users(admin_client, admin, viewer):
    text = admin_client.get("/users").text
    assert admin.email in text and viewer.email in text
