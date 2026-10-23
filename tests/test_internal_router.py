import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from backend.config import settings
from backend.models import CallLog, Transcript
from backend.services.live_calls import registry

SECRET = {"X-Internal-Secret": settings.internal_api_secret}
UUID = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"


@pytest.fixture(autouse=True)
def _clear_registry():
    registry.clear()
    yield
    registry.clear()


def _ingest_payload(**overrides):
    return {
        "call_uuid": UUID, "caller_id": "+15550001234", "caller_name": "Jane Doe",
        "disposition": "completed", "duration_seconds": 60, "started_at": "2026-10-23T10:00:00",
        "ai_summary": "Wanted opening hours.", "action_items": ["None"],
        "transcripts": [
            {"speaker": "ai", "text": "Good morning, Test Corp.", "timestamp_ms": 0},
            {"speaker": "caller", "text": "What are your hours?", "timestamp_ms": 1500},
        ],
        **overrides,
    }


def test_internal_config_requires_secret(client, tenant):
    assert client.get(f"/internal/config/{tenant.id}").status_code == 403
    assert client.get(f"/internal/config/{tenant.id}", headers={"X-Internal-Secret": "wrong"}).status_code == 403


def test_internal_rejects_non_loopback_clients(app, tenant):
    remote = TestClient(app, client=("203.0.113.9", 40000))
    assert remote.get(f"/internal/config/{tenant.id}", headers=SECRET).status_code == 403


def test_internal_config_returns_call_handling_config(client, tenant):
    resp = client.get(f"/internal/config/{tenant.id}", headers=SECRET)
    assert resp.status_code == 200
    body = resp.json()
    assert body["ai_persona_prompt"] == "You are a receptionist."
    assert body["department_extensions"] == {"billing": "1001", "support": "1002"}
    assert body["ai_fallback_extension"] == "100"
    assert body["tenant_name"] == "Test Corp"
    assert not {"ami_password", "ami_password_enc"} & body.keys()


def test_internal_config_404_for_inactive_tenant(client, db, tenant):
    tenant.is_active = False
    db.commit()
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).status_code == 404


def test_ingest_creates_call_log_with_encrypted_transcripts(client, db, tenant):
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=_ingest_payload(), headers=SECRET)
    assert resp.status_code == 201
    assert resp.json()["caller_id"] == "+15550001234"
    log = db.scalar(select(CallLog))
    assert [t.text for t in log.transcripts] == ["Good morning, Test Corp.", "What are your hours?"]
    raw = db.execute(text("SELECT text FROM transcripts")).scalars().all()
    assert all("hours" not in r for r in raw)


def test_ingest_is_idempotent_on_call_uuid(client, db, tenant):
    first = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=_ingest_payload(), headers=SECRET)
    second = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=_ingest_payload(), headers=SECRET)
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert db.scalar(select(func.count(CallLog.id))) == 1
    assert db.scalar(select(func.count(Transcript.id))) == 2


def test_ingest_unknown_tenant_404(client):
    assert client.post("/internal/calls/ingest?tenant_id=999", json=_ingest_payload(), headers=SECRET).status_code == 404


def test_ingest_requires_secret(client, tenant):
    assert client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=_ingest_payload()).status_code == 403


def test_live_update_tracked_until_ingest(client, tenant):
    resp = client.post(
        "/internal/calls/live",
        json={"call_uuid": UUID, "tenant_id": tenant.id, "caller_id": "+1555", "status": "in_progress",
              "started_at": "2026-10-23T10:00:00"},
        headers=SECRET,
    )
    assert resp.status_code == 202
    assert [c["call_uuid"] for c in registry.active(tenant.id)] == [UUID]
    client.post("/internal/calls/live", json={"call_uuid": UUID, "tenant_id": tenant.id, "caller_name": "Jane"},
                headers=SECRET)
    (call,) = registry.active(tenant.id)
    assert call["caller_name"] == "Jane" and call["caller_id"] == "+1555"

    client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=_ingest_payload(), headers=SECRET)
    assert registry.active(tenant.id) == []


def test_ingest_triggers_email_notification_job(client, tenant, monkeypatch):
    import uuid
    from unittest.mock import MagicMock
    from backend.routers import internal as internal_router

    mock_job = MagicMock()
    monkeypatch.setattr(internal_router, "send_call_summary_job", mock_job)

    random_uuid = str(uuid.uuid4())
    resp = client.post(
        f"/internal/calls/ingest?tenant_id={tenant.id}",
        json=_ingest_payload(call_uuid=random_uuid),
        headers=SECRET,
    )
    assert resp.status_code == 201, resp.json()
    assert mock_job.called
    assert mock_job.call_args[0][0] == tenant.id
    assert mock_job.call_args[0][1] == resp.json()["id"]


def test_live_ended_status_clears_the_call(client, tenant):
    """Review I9: the dashboard must clear a call even when its record never reached ingest."""
    client.post("/internal/calls/live", json={"call_uuid": UUID, "tenant_id": tenant.id, "status": "in_progress"},
                headers=SECRET)
    resp = client.post("/internal/calls/live", json={"call_uuid": UUID, "tenant_id": tenant.id, "status": "ended"},
                       headers=SECRET)
    assert resp.status_code == 202
    assert registry.active(tenant.id) == []
