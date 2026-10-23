import httpx

from telephony.backend_client import BackendClient

SECRET = "s3cret-internal-key"


def client_with(handler) -> BackendClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://backend")
    return BackendClient("http://backend", SECRET, http=http, retries=3, backoff=0)


async def test_get_config_sends_secret_and_returns_json():
    def handler(request):
        assert request.headers["X-Internal-Secret"] == SECRET
        assert request.url.path == "/internal/config/7"
        return httpx.Response(200, json={"tenant_id": 7, "tenant_name": "Acme"})

    assert (await client_with(handler).get_config(7))["tenant_name"] == "Acme"


async def test_get_config_missing_tenant_returns_none():
    assert await client_with(lambda r: httpx.Response(404)).get_config(7) is None


async def test_ingest_retries_server_errors():
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(503) if len(attempts) < 3 else httpx.Response(201, json={"id": 1})

    assert await client_with(handler).ingest(7, {"caller_id": "x"}) is True
    assert len(attempts) == 3
    assert attempts[0].url.params["tenant_id"] == "7"


async def test_ingest_does_not_retry_rejections():
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(422, json={"detail": "bad"})

    assert await client_with(handler).ingest(7, {}) is False
    assert len(attempts) == 1


async def test_ingest_network_failure_returns_false():
    def handler(request):
        raise httpx.ConnectError("refused")

    assert await client_with(handler).ingest(7, {}) is False


async def test_post_live_is_best_effort():
    def handler(request):
        raise httpx.ConnectError("refused")

    await client_with(handler).post_live({"call_uuid": "x", "tenant_id": 1})  # must not raise
