"""The reception view (#64): how long a caller has waited on a transfer, and the times it turns amber and red."""
import pytest

from backend.services.live_calls import registry

H = {"X-CSRF-Token": "test-csrf-token"}
CALL = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"


@pytest.fixture(autouse=True)
def _clean():
    registry.clear()
    yield
    registry.clear()


def test_the_wait_starts_when_the_call_reaches_a_transfer():
    registry.upsert(CALL, 1, status="in_progress")
    assert "waiting_since" not in registry.active(1)[0]
    registry.upsert(CALL, 1, status="transferring")
    assert registry.active(1)[0]["waiting_since"]


def test_more_news_about_the_same_wait_does_not_restart_it():
    registry.upsert(CALL, 1, status="transferring")
    first = registry.active(1)[0]["waiting_since"]
    registry.upsert(CALL, 1, status="transferring", department="sales")
    registry.upsert(CALL, 1, intent="sales")
    assert registry.active(1)[0]["waiting_since"] == first


def test_the_wait_ends_when_the_call_leaves_the_transfer_and_a_new_one_starts_fresh():
    registry.upsert(CALL, 1, status="transferring")
    registry.upsert(CALL, 1, status="in_progress")  # nobody answered: Keeva came back
    assert "waiting_since" not in registry.active(1)[0]
    registry.upsert(CALL, 1, status="transferring")
    assert registry.active(1)[0]["waiting_since"]


def test_the_waiting_times_start_at_30_and_60_seconds(admin_client, tenant):
    body = admin_client.get(f"/api/tenants/{tenant.id}").json()
    assert (body["wait_amber_seconds"], body["wait_red_seconds"]) == (30, 60)


def test_admins_change_the_waiting_times(admin_client, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"wait_amber_seconds": 20, "wait_red_seconds": 45},
                            headers=H)
    assert resp.status_code == 200
    assert (resp.json()["wait_amber_seconds"], resp.json()["wait_red_seconds"]) == (20, 45)


@pytest.mark.parametrize("body", [
    {"wait_amber_seconds": 4}, {"wait_amber_seconds": 601}, {"wait_red_seconds": 9}, {"wait_red_seconds": 1201},
    {"wait_amber_seconds": 60, "wait_red_seconds": 60},  # red must come after amber
    {"wait_amber_seconds": 90},                          # and also against the red time already saved (60)
    {"wait_red_seconds": 20},                            # and against the amber time already saved (30)
    {"wait_amber_seconds": None},
])
def test_unworkable_waiting_times_are_refused(admin_client, tenant, body):
    assert admin_client.put(f"/api/tenants/{tenant.id}", json=body, headers=H).status_code == 422


def test_the_live_call_carries_the_organisations_times_while_it_waits(client, db, tenant):
    tenant.wait_amber_seconds, tenant.wait_red_seconds = 20, 45
    db.commit()
    resp = client.post(
        "/internal/calls/live",
        json={"call_uuid": CALL, "tenant_id": tenant.id, "status": "transferring"},
        headers={"X-Internal-Secret": "test-internal-secret-123"})
    assert resp.status_code == 202
    (call,) = registry.active(tenant.id)
    assert (call["wait_amber_seconds"], call["wait_red_seconds"]) == (20, 45)
    assert call["waiting_since"]
