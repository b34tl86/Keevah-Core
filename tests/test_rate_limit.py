"""The default per-client limit on the dashboard API (CHANGELOG known issue: it was never applied)."""
from backend.middleware.rate_limit import DEFAULT_LIMIT

LIMIT = int(DEFAULT_LIMIT.split("/")[0])


def test_api_requests_beyond_the_default_limit_get_429(super_admin_client):
    for _ in range(LIMIT):
        assert super_admin_client.get("/api/metrics").status_code == 200
    resp = super_admin_client.get("/api/metrics")
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) > 0


def test_the_default_limit_is_shared_across_api_and_auth_paths(super_admin_client):
    for _ in range(LIMIT):
        super_admin_client.get("/auth/me")
    assert super_admin_client.get("/api/metrics").status_code == 429


def test_internal_telephony_api_is_never_rate_limited(client, tenant):
    # Telephony posts live updates and call records from loopback; a 429 there loses call data.
    headers = {"X-Internal-Secret": "test-internal-secret-123"}
    for _ in range(LIMIT + 5):
        assert client.get(f"/internal/config/{tenant.id}", headers=headers).status_code == 200


def test_dashboard_pages_and_assets_are_not_counted(client):
    for _ in range(LIMIT + 5):
        assert client.get("/assets/index-abc123.js").status_code == 200
    assert client.get("/auth/me").status_code == 401  # API still reachable: page loads used no budget
