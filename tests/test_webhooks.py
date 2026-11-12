"""Webhooks (#40): Settings → Webhooks, the events the backend queues, and the delivery job that sends them."""
import hashlib
import hmac
import json
import socket
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.config import settings
from backend.database import utcnow
from backend.models import AuditEvent, MemberRole, Role, Webhook, WebhookDelivery
from backend.services import webhooks
from backend.services.live_calls import registry
from tests.conftest import authenticate, make_call_log, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}
UUID = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f61"
PUBLIC_IP = "93.184.216.34"
URL = "https://hooks.example.com/keevah?x=1"


@pytest.fixture(autouse=True)
def _clean_registry():
    registry.clear()
    yield
    registry.clear()


@pytest.fixture
def resolves_to(monkeypatch):
    """Every name resolves to the address given (a public one by default)."""
    answer = {"ip": PUBLIC_IP}

    def fake(host, port, *args, **kwargs):
        family = socket.AF_INET6 if ":" in answer["ip"] else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (answer["ip"], port))]

    monkeypatch.setattr(webhooks, "_resolve", fake)
    return answer


@pytest.fixture
def receiver(monkeypatch, resolves_to):
    """Requests go here instead of the network: each is recorded, and the answer is `status` (200)."""
    state = {"status": 200, "requests": [], "raise": None}

    def handle(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        if state["raise"] is not None:
            raise state["raise"]
        return httpx.Response(state["status"], headers={"Location": "http://169.254.169.254/"})

    monkeypatch.setattr(webhooks, "_transport", httpx.MockTransport(handle))
    return state


@pytest.fixture
def sessions(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _hook(db, tenant, **fields) -> Webhook:
    values = {"url": URL, "events": list(webhooks.EVENTS), "secret": "whsec_test-secret-value", **fields}
    hook = Webhook(tenant_id=tenant.id, **values)
    db.add(hook)
    db.commit()
    return hook


def _deliveries(db, **where) -> list[WebhookDelivery]:
    db.expire_all()
    query = select(WebhookDelivery).order_by(WebhookDelivery.id)
    for key, value in where.items():
        query = query.where(getattr(WebhookDelivery, key) == value)
    return list(db.scalars(query))


def _create(client, tenant, **body):
    payload = {"url": URL, "events": ["call.ended"], **body}
    return client.post(f"/api/tenants/{tenant.id}/webhooks", json=payload, headers=H)


# ------------------------------------------------------------------ Settings → Webhooks


def test_an_admin_adds_a_webhook_and_sees_its_secret_once(admin_client, db, tenant):
    resp = _create(admin_client, tenant, description="CRM", events=["message.taken", "call.ended"])
    assert resp.status_code == 201, resp.json()
    body = resp.json()
    assert body["secret"].startswith("whsec_") and len(body["secret"]) > 30
    assert body["events"] == ["call.ended", "message.taken"]  # in the documented order
    listed = admin_client.get(f"/api/tenants/{tenant.id}/webhooks").json()
    assert [w["id"] for w in listed] == [body["id"]] and "secret" not in listed[0]
    assert db.get(Webhook, body["id"]).secret == body["secret"]
    line = db.scalar(select(AuditEvent).where(AuditEvent.action == "webhook.created"))
    assert line.tenant_id == tenant.id and line.details["site"] == "https://hooks.example.com"
    assert body["secret"] not in json.dumps(line.details) and "keevah?x=1" not in json.dumps(line.details)


@pytest.mark.parametrize(("url", "why"), [
    ("ftp://example.com/x", "full web address"),
    ("https://user:pw@example.com/x", "user name and password"),
    ("https://127.0.0.1/hook", "private network"),
    ("https://10.0.0.5/hook", "private network"),
    ("https://169.254.169.254/latest/meta-data", "private network"),
    ("https://[::1]/hook", "private network"),
    ("https://localhost:8000/hook", "private network"),
    ("https://printer.local/hook", "private network"),
])
def test_addresses_that_cant_be_used_are_refused(admin_client, tenant, url, why):
    resp = _create(admin_client, tenant, url=url)
    assert resp.status_code == 422
    assert why in json.dumps(resp.json())


def test_production_needs_https(admin_client, tenant, monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    resp = _create(admin_client, tenant, url="http://hooks.example.com/x")
    assert resp.status_code == 422 and "https://" in json.dumps(resp.json())


def test_include_transcript_needs_transcript_access(app, db, tenant):
    """A custom role that manages integrations but can't read transcripts can't send them elsewhere."""
    role = Role(tenant_id=tenant.id, name="Integrator", description="", caps=["integrations.manage", "calls.view"],
                is_builtin=False)
    db.add(role)
    db.commit()
    from fastapi.testclient import TestClient

    person = make_member(db, tenant, "integrator@test.com", role)
    client = authenticate(TestClient(app), person)
    assert _create(client, tenant, include_transcript=True).status_code == 403
    assert _create(client, tenant, include_transcript=False).status_code == 201


def test_someone_limited_to_departments_cant_set_one_up(app, db, tenant):
    role = Role(tenant_id=tenant.id, name="Billing lead", description="", caps=["integrations.manage", "calls.view"],
                is_builtin=False)
    db.add(role)
    db.commit()
    from fastapi.testclient import TestClient

    person = make_member(db, tenant, "lead@test.com", role, departments=["billing"])
    client = authenticate(TestClient(app), person)
    assert _create(client, tenant).status_code == 403


def test_managers_and_staff_cant_see_webhooks(manager_client, staff_client, tenant):
    for client in (manager_client, staff_client):
        assert client.get(f"/api/tenants/{tenant.id}/webhooks").status_code == 403


def test_another_organisations_webhook_is_not_found(admin_client, db, tenant, bluebay):
    theirs = _hook(db, bluebay)
    base = f"/api/tenants/{tenant.id}/webhooks/{theirs.id}"
    assert admin_client.patch(base, json={"description": "x"}, headers=H).status_code == 404
    assert admin_client.get(f"{base}/deliveries").status_code == 404
    assert admin_client.post(f"{base}/secret", headers=H).status_code == 404
    assert admin_client.delete(base, headers=H).status_code == 404


def test_change_rotate_switch_off_and_delete_are_audited(admin_client, db, tenant):
    hook = _hook(db, tenant, description="CRM")
    base = f"/api/tenants/{tenant.id}/webhooks/{hook.id}"
    resp = admin_client.patch(base, json={"events": ["call.started"], "is_active": False}, headers=H)
    assert resp.status_code == 200 and resp.json()["is_active"] is False
    rotated = admin_client.post(f"{base}/secret", headers=H).json()["secret"]
    db.expire_all()
    assert rotated.startswith("whsec_") and db.get(Webhook, hook.id).secret == rotated
    assert admin_client.delete(base, headers=H).status_code == 204
    actions = [e.action for e in db.scalars(select(AuditEvent).order_by(AuditEvent.id))]
    assert actions == ["webhook.updated", "webhook.secret_rotated", "webhook.deleted"]
    assert all(rotated not in json.dumps(e.details) for e in db.scalars(select(AuditEvent)))


def test_switching_back_on_starts_afresh(admin_client, db, tenant):
    hook = _hook(db, tenant, is_active=False, consecutive_failures=60, failing_since=utcnow(),
                 disabled_reason="Its receiver failed")
    resp = admin_client.patch(f"/api/tenants/{tenant.id}/webhooks/{hook.id}", json={"is_active": True}, headers=H)
    assert resp.json()["is_active"] is True and resp.json()["disabled_reason"] is None
    assert resp.json()["consecutive_failures"] == 0


# ------------------------------------------------------------------ events


def test_emit_queues_for_switched_on_webhooks_that_asked(db, tenant, bluebay):
    wanted = _hook(db, tenant, events=["call.ended"])
    _hook(db, tenant, events=["call.started"])
    _hook(db, tenant, events=["call.ended"], is_active=False)
    _hook(db, bluebay, events=["call.ended"])
    assert webhooks.emit(db, tenant.id, "call.ended", {"at": utcnow(), "transcript": ["x"]}) == 1
    db.commit()
    (delivery,) = _deliveries(db)
    assert delivery.webhook_id == wanted.id and delivery.status == "pending"
    assert delivery.payload["event"] == "call.ended" and delivery.payload["id"].startswith("evt_")
    assert delivery.payload["organisation_id"] == tenant.id
    assert delivery.payload["data"]["at"].endswith("Z")
    assert "transcript" not in delivery.payload["data"]


def test_the_transcript_goes_only_where_it_was_switched_on(db, tenant):
    with_it = _hook(db, tenant, include_transcript=True)
    _hook(db, tenant)
    webhooks.emit(db, tenant.id, "call.ended", {"call_id": 1, "transcript": [{"text": "hello"}]})
    db.commit()
    sent = {d.webhook_id: d.payload["data"] for d in _deliveries(db)}
    assert sent[with_it.id]["transcript"] == [{"text": "hello"}]
    assert [("transcript" in data) for hook_id, data in sent.items() if hook_id != with_it.id] == [False]
    assert len({d.event_id for d in _deliveries(db)}) == 1  # one event, one id


def test_an_unknown_event_is_a_mistake(db, tenant):
    with pytest.raises(ValueError):
        webhooks.emit(db, tenant.id, "call.exploded", {})


def _ingest(client, tenant, **fields):
    payload = {"call_uuid": UUID, "caller_id": "+15550001234", "caller_name": "Jane Doe", "disposition": "completed",
               "duration_seconds": 60, "started_at": "2026-10-23T10:00:00", "ai_summary": "Wanted opening hours.",
               "action_items": ["Ring back"],
               "transcripts": [{"speaker": "caller", "text": "What are your hours?", "timestamp_ms": 0}], **fields}
    return client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=payload, headers=SECRET)


def test_a_stored_call_sends_call_ended(client, db, tenant):
    _hook(db, tenant, include_transcript=True)
    assert _ingest(client, tenant).status_code == 201
    (delivery,) = _deliveries(db)
    data = delivery.payload["data"]
    assert delivery.event == "call.ended"
    assert data["caller_number"] == "+15550001234" and data["outcome"] == "completed"
    assert data["summary"] == "Wanted opening hours." and data["action_items"] == ["Ring back"]
    assert data["started_at"] == "2026-10-23T10:00:00Z" and data["call_uuid"] == UUID
    assert data["transcript"] == [{"speaker": "caller", "text": "What are your hours?", "at_ms": 0}]
    assert _ingest(client, tenant).status_code == 200  # the same call again: nothing more
    assert len(_deliveries(db)) == 1


def test_a_message_and_a_transfer_send_their_own_events(client, db, tenant):
    _hook(db, tenant)
    _ingest(client, tenant, disposition="voicemail", voicemail_message="Ring me", callback_number="+15550002222")
    _ingest(client, tenant, call_uuid="4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f62", disposition="transferred",
            transferred_to_extension="1001",
            transfer_attempts=[{"department": "billing", "style": "cold", "outcome": "put_through"}])
    events = [d.event for d in _deliveries(db)]
    assert events == ["call.ended", "message.taken", "call.ended", "call.transferred"]
    transferred = _deliveries(db, event="call.transferred")[0].payload["data"]
    assert transferred["transfers"] == [{"department": "billing", "person": None, "style": "cold",
                                         "outcome": "put_through"}]
    assert _deliveries(db, event="message.taken")[0].payload["data"]["message"] == "Ring me"


def test_test_calls_send_nothing(client, db, tenant, monkeypatch):
    _hook(db, tenant)
    from backend.services import test_calls

    monkeypatch.setattr(test_calls, "claimed_by", lambda *a, **k: object())
    monkeypatch.setattr(test_calls, "finish", lambda *a, **k: None)
    _ingest(client, tenant)
    client.post("/internal/calls/live", json={"call_uuid": UUID, "tenant_id": tenant.id, "status": "in_progress"},
                headers=SECRET)
    assert _deliveries(db) == []


def test_a_new_live_call_sends_call_started_once(client, db, tenant):
    _hook(db, tenant)
    live = {"call_uuid": UUID, "tenant_id": tenant.id, "caller_id": "+15550001234", "status": "in_progress",
            "started_at": "2026-10-23T10:00:00"}
    assert client.post("/internal/calls/live", json=live, headers=SECRET).status_code == 202
    assert client.post("/internal/calls/live", json={**live, "caller_name": "Jane"}, headers=SECRET).status_code == 202
    (delivery,) = _deliveries(db)
    assert delivery.event == "call.started"
    assert delivery.payload["data"] == {"call_uuid": UUID, "started_at": "2026-10-23T10:00:00Z",
                                        "caller_number": "+15550001234", "caller_name": None}


def test_a_failure_to_queue_never_loses_the_call(client, db, tenant, monkeypatch):
    _hook(db, tenant)

    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(webhooks, "notify_call_stored", broken)
    assert _ingest(client, tenant).status_code == 201


# ------------------------------------------------------------------ sending


def _signature_ok(request: httpx.Request, secret: str) -> bool:
    parts = dict(p.split("=", 1) for p in request.headers["Keevah-Signature"].split(","))
    expected = hmac.new(secret.encode(), f"{parts['t']}.".encode() + request.content, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, parts["v1"])


def test_a_delivery_is_signed_and_sent_to_the_checked_address(db, tenant, sessions, receiver):
    hook = _hook(db, tenant)
    webhooks.emit(db, tenant.id, "call.ended", {"call_id": 5})
    db.commit()
    assert webhooks.deliver_due(sessions) == 1
    (request,) = receiver["requests"]
    assert request.url.host == PUBLIC_IP and request.url.path == "/keevah" and request.url.query == b"x=1"
    assert request.headers["Host"] == "hooks.example.com"
    assert request.extensions.get("sni_hostname") == "hooks.example.com"
    assert request.headers["Keevah-Event"] == "call.ended"
    assert _signature_ok(request, hook.secret)
    assert json.loads(request.content)["data"] == {"call_id": 5}
    (delivery,) = _deliveries(db)
    assert delivery.status == "delivered" and delivery.attempts == 1 and delivery.last_status_code == 200
    assert delivery.history[0]["status_code"] == 200
    assert db.get(Webhook, hook.id).last_success_at is not None


def test_a_failure_is_retried_later_and_logged_without_the_secret(db, tenant, sessions, receiver):
    hook = _hook(db, tenant)
    receiver["status"] = 500
    webhooks.emit(db, tenant.id, "call.ended", {})
    db.commit()
    webhooks.deliver_due(sessions)
    (delivery,) = _deliveries(db)
    assert delivery.status == "pending" and delivery.attempts == 1
    assert delivery.last_error == "The receiver answered 500"
    gap = delivery.next_attempt_at - utcnow()
    assert timedelta(seconds=20) < gap < timedelta(seconds=40)
    assert webhooks.deliver_due(sessions) == 0  # not due yet
    assert hook.secret not in json.dumps(delivery.history)
    db.expire_all()
    assert db.get(Webhook, hook.id).consecutive_failures == 1


def test_it_gives_up_after_the_last_retry(db, tenant, sessions, receiver):
    _hook(db, tenant)
    receiver["status"] = 503
    webhooks.emit(db, tenant.id, "call.ended", {})
    db.commit()
    for _ in range(webhooks.MAX_ATTEMPTS):
        db.execute(WebhookDelivery.__table__.update().values(next_attempt_at=utcnow() - timedelta(seconds=1)))
        db.commit()
        webhooks.deliver_due(sessions)
    (delivery,) = _deliveries(db)
    assert delivery.status == "failed" and delivery.attempts == webhooks.MAX_ATTEMPTS
    assert delivery.next_attempt_at is None
    assert sum(webhooks.BACKOFF, timedelta()) > timedelta(hours=23)


def test_redirects_are_never_followed(db, tenant, sessions, receiver):
    _hook(db, tenant)
    receiver["status"] = 302
    webhooks.emit(db, tenant.id, "call.ended", {})
    db.commit()
    webhooks.deliver_due(sessions)
    assert len(receiver["requests"]) == 1
    assert "redirect" in _deliveries(db)[0].last_error


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "169.254.169.254", "::1", "fd00::1", "::ffff:192.168.1.1"])
def test_a_name_that_resolves_to_a_private_address_is_never_sent_to(db, tenant, sessions, receiver, resolves_to, ip):
    resolves_to["ip"] = ip
    _hook(db, tenant)
    webhooks.emit(db, tenant.id, "call.ended", {})
    db.commit()
    webhooks.deliver_due(sessions)
    assert receiver["requests"] == []
    assert "private network" in _deliveries(db)[0].last_error


def test_a_timeout_is_logged_in_plain_words(db, tenant, sessions, receiver):
    _hook(db, tenant)
    receiver["raise"] = httpx.ReadTimeout("read timed out")
    webhooks.emit(db, tenant.id, "call.ended", {})
    db.commit()
    webhooks.deliver_due(sessions)
    assert _deliveries(db)[0].last_error == "No answer within 10 seconds"


def test_a_switched_off_webhook_drops_what_it_had_queued(db, tenant, sessions, receiver):
    hook = _hook(db, tenant)
    webhooks.emit(db, tenant.id, "call.ended", {})
    hook.is_active = False
    db.commit()
    webhooks.deliver_due(sessions)
    assert receiver["requests"] == []
    assert _deliveries(db)[0].status == "failed"


def test_many_failures_for_a_day_switch_it_off_and_tell_the_owners(db, tenant, sessions, receiver, mail_server):
    make_member(db, tenant, "boss@test.com", MemberRole.owner)
    hook = _hook(db, tenant, description="CRM", consecutive_failures=webhooks.DISABLE_AFTER_FAILURES - 1,
                 failing_since=utcnow() - timedelta(hours=25))
    receiver["status"] = 500
    webhooks.emit(db, tenant.id, "call.ended", {})
    webhooks.emit(db, tenant.id, "call.started", {})
    db.commit()
    webhooks.deliver_due(sessions, limit=1)
    db.expire_all()
    hook = db.get(Webhook, hook.id)
    assert hook.is_active is False and "more than a day" in hook.disabled_reason
    assert [d.status for d in _deliveries(db)] == ["failed", "failed"]
    assert _deliveries(db)[1].last_error == webhooks.SWITCHED_OFF
    line = db.scalar(select(AuditEvent).where(AuditEvent.action == "webhook.disabled"))
    assert line.tenant_id == tenant.id and line.details["webhook"] == "CRM"
    assert [m["to"] for m in mail_server] == ["boss@test.com"]
    assert "Settings → Webhooks" in mail_server[0]["text"]


def test_failures_within_a_day_keep_it_on(db, tenant, sessions, receiver):
    hook = _hook(db, tenant, consecutive_failures=500, failing_since=utcnow() - timedelta(hours=2))
    receiver["status"] = 500
    webhooks.emit(db, tenant.id, "call.ended", {})
    db.commit()
    webhooks.deliver_due(sessions)
    db.expire_all()
    assert db.get(Webhook, hook.id).is_active is True


def test_send_test_and_resend(admin_client, db, tenant, sessions, receiver):
    hook = _hook(db, tenant)
    base = f"/api/tenants/{tenant.id}/webhooks/{hook.id}"
    queued = admin_client.post(f"{base}/test", headers=H)
    assert queued.status_code == 202 and queued.json()["event"] == "webhook.test"
    assert admin_client.post(f"{base}/deliveries/{queued.json()['id']}/resend", headers=H).status_code == 409
    webhooks.deliver_due(sessions)
    again = admin_client.post(f"{base}/deliveries/{queued.json()['id']}/resend", headers=H)
    assert again.status_code == 202 and again.json()["event_id"] == queued.json()["event_id"]
    webhooks.deliver_due(sessions)
    log = admin_client.get(f"{base}/deliveries").json()
    assert [d["status"] for d in log] == ["delivered", "delivered"]
    assert len(receiver["requests"]) == 2


def test_old_deliveries_are_cleared_away(db, tenant, sessions):
    hook = _hook(db, tenant)
    old = utcnow() - timedelta(days=31)
    db.add_all([
        WebhookDelivery(tenant_id=tenant.id, webhook_id=hook.id, event="call.ended", event_id="evt_a", payload={},
                        status="delivered", created_at=old),
        WebhookDelivery(tenant_id=tenant.id, webhook_id=hook.id, event="call.ended", event_id="evt_b", payload={},
                        status="pending", created_at=old),
        WebhookDelivery(tenant_id=tenant.id, webhook_id=hook.id, event="call.ended", event_id="evt_c", payload={},
                        status="failed"),
    ])
    db.commit()
    assert webhooks.purge_old(sessions) == 1
    assert sorted(d.event_id for d in _deliveries(db)) == ["evt_b", "evt_c"]


def test_the_payload_is_encrypted_at_rest(db, tenant):
    from sqlalchemy import text

    _hook(db, tenant)
    call = make_call_log(db, tenant, call_uuid=UUID)
    webhooks.notify_call_stored(db, call)
    db.commit()
    raw = db.execute(text("SELECT payload, url FROM webhook_deliveries JOIN webhooks ON webhooks.id = webhook_id"))
    payload, url = raw.one()
    assert "John Smith" not in payload and "hooks.example.com" not in url


def test_the_delivery_job_is_registered():
    assert {job.name for job in webhooks.jobs(None)} == {"webhooks", "webhook-log-cleanup"}
