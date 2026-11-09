import asyncio
import json
from datetime import timedelta

import pytest

from backend.database import utcnow
from fastapi.testclient import TestClient

from backend.models import Disposition
from backend.routers.dashboard import scope_checker, sse_events
from backend.services.live_calls import LiveCallRegistry, registry
from tests.conftest import csrf_headers, login, make_call_log, make_tenant


@pytest.fixture(autouse=True)
def _clear_registry():
    registry.clear()
    yield
    registry.clear()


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


async def test_scope_checker_turns_false_after_logout(app, admin):
    client = TestClient(app)
    login(client, admin.email)
    check = scope_checker(app, client.cookies.get("access_token"), None, (admin.tenant_id, None, True))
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


def test_call_logs_search_tolerates_blank_fields(viewer_client, db, tenant):
    # The dashboard's filter form can send every field, empty ones included.
    make_call_log(db, tenant, caller_name="Alice Match")
    make_call_log(db, tenant, caller_name="Bob Other")
    blank = "disposition=&date_from=&date_to=&caller_id=&caller_name=&caller_company=&reference_number=&tenant_id="
    body = viewer_client.get(f"/api/call-logs?q=alice&{blank}").json()
    assert [item["caller_name"] for item in body["items"]] == ["Alice Match"]
    assert viewer_client.get(f"/api/call-logs?{blank}").json()["total"] == 2


def test_call_logs_invalid_date_still_rejected(viewer_client):
    assert viewer_client.get("/api/call-logs?date_from=not-a-date").status_code == 422


def test_call_log_list_and_detail_return_caller_text_verbatim(admin_client, db, tenant):
    # JSON carries the raw text; the React app renders it as text nodes (never as HTML).
    log = make_call_log(db, tenant, caller_name="<script>alert(1)</script>")
    assert admin_client.get("/api/call-logs").json()["items"][0]["caller_name"] == "<script>alert(1)</script>"
    assert admin_client.get(f"/api/call-logs/{log.id}").json()["caller_name"] == "<script>alert(1)</script>"


def test_tenant_api_never_returns_the_ami_secret(admin_client, db, tenant):
    tenant.ami_password_enc = "gAAAA-ciphertext-marker"
    db.commit()
    resp = admin_client.get(f"/api/tenants/{tenant.id}")
    assert resp.status_code == 200
    assert "ami_password" not in resp.json() and "gAAAA-ciphertext-marker" not in resp.text
