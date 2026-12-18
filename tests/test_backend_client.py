import json
import logging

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


async def test_search_knowledge_returns_passages_with_secret():
    def handler(request):
        assert request.headers["X-Internal-Secret"] == SECRET
        assert request.url.path == "/internal/knowledge/7/search"
        assert request.url.params["q"] == "does it ship?"
        return httpx.Response(200, json={"passages": [{"text": "Yes", "source": "FAQ", "locator": "1", "kind": "document"}]})

    assert (await client_with(handler).search_knowledge(7, "does it ship?"))[0]["text"] == "Yes"


async def test_search_knowledge_fails_soft():
    assert await client_with(lambda r: httpx.Response(200, json={})).search_knowledge(7, "q") == []


async def test_search_knowledge_outage_is_none_not_empty():
    assert await client_with(lambda r: httpx.Response(500)).search_knowledge(7, "q") is None
    assert await client_with(lambda r: httpx.Response(200, content=b"not json")).search_knowledge(7, "q") is None

    def boom(request):
        raise httpx.ConnectError("down")

    assert await client_with(boom).search_knowledge(7, "q") is None


async def test_search_knowledge_has_a_hard_deadline(monkeypatch):
    import asyncio

    import telephony.backend_client as module

    monkeypatch.setattr(module, "SEARCH_DEADLINE", 0.05)

    async def slow(request):
        await asyncio.sleep(5)

    http = httpx.AsyncClient(transport=httpx.MockTransport(slow), base_url="http://backend")
    assert await BackendClient("http://backend", SECRET, http=http).search_knowledge(7, "q") is None


TEST_TOKEN = "q3Jz8x-Tn_4bYw2LkPa9sVd0eRf7GhUc1MiNo5Xy6Zt"
CALL = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"


async def test_claim_test_call_posts_the_token_and_returns_the_answer():
    def handler(request):
        assert request.method == "POST" and request.url.path == "/internal/test-calls/claim"
        assert request.headers["X-Internal-Secret"] == SECRET
        assert json.loads(request.content) == {"token": TEST_TOKEN, "tenant_id": 7, "call_uuid": CALL}
        return httpx.Response(200, json={"ok": False, "reason": "This line is set up for another organisation."})

    assert await client_with(handler).claim_test_call(TEST_TOKEN, 7, CALL) == {
        "ok": False, "reason": "This line is set up for another organisation."}


async def test_claim_test_call_that_cant_be_asked_returns_none(caplog):
    caplog.set_level(logging.DEBUG)

    def refused(request):
        raise httpx.ConnectError("refused")

    for handler in (refused, lambda r: httpx.Response(500), lambda r: httpx.Response(403),
                    lambda r: httpx.Response(200, text="not json"), lambda r: httpx.Response(200, json={"ok": "yes"}),
                    lambda r: httpx.Response(200, json=["ok"])):
        assert await client_with(handler).claim_test_call(TEST_TOKEN, 7, CALL) is None
    assert TEST_TOKEN not in caplog.text


async def test_ingest_of_a_recorded_call_sends_the_same_json_with_the_secret_on_every_try():
    """A recording's JSON is made once, off the event loop (#32): each retry sends the same body, as JSON."""
    payload = {"call_uuid": "u", "recording": "T2dnUw==" * 1000}
    attempts = []

    def handler(request):
        attempts.append(request)
        return httpx.Response(503) if len(attempts) < 2 else httpx.Response(201, json={"id": 1})

    assert await client_with(handler).ingest(7, payload) is True
    assert len(attempts) == 2
    for request in attempts:
        assert request.headers["X-Internal-Secret"] == SECRET
        assert request.headers["Content-Type"] == "application/json"
        assert json.loads(request.content) == payload
