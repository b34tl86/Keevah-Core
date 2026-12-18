import hashlib
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from backend.config import settings
from backend.models import CallLog, Transcript
from backend.services.live_calls import registry

SECRET = {"X-Internal-Secret": settings.internal_api_secret}
UUID = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"


@pytest.fixture(autouse=True)
def _hashing_fake_floor(monkeypatch):
    """The floor these tests' bag-of-words vectors were written against (the real one is measured on Gemini's)."""
    monkeypatch.setattr(settings, "knowledge_relevance_floor", 0.35)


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


def test_internal_config_carries_meetings(client, db, tenant):
    body = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert (body["meetings_enabled"], body["meetings_max_people"]) == (False, 6)
    tenant.meetings_enabled, tenant.meetings_max_people = True, 9
    db.commit()
    body = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert (body["meetings_enabled"], body["meetings_max_people"]) == (True, 9)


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


def _vec(text):
    v = [0.0] * 64
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        v[int(hashlib.md5(word.encode()).hexdigest(), 16) % 64] += 1.0
    return v


async def _fake_embedder(texts):
    return [_vec(t) for t in texts]


def _note(db, tenant, text):
    import asyncio

    from backend.models import KnowledgeSource
    from backend.services.knowledge.index import index_source

    source = KnowledgeSource(tenant_id=tenant.id, kind="note", title="Note", note_text=text, status="reading")
    db.add(source)
    db.commit()
    asyncio.run(index_source(db, source.id, _fake_embedder))
    return source


def test_the_config_carries_the_staff_list(client, db, tenant):
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["staff_directory"] == []
    tenant.staff_directory = [{"name": "John Smith", "extension": "1023", "department": "billing"}]
    db.commit()
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["staff_directory"] == [
        {"name": "John Smith", "extension": "1023", "department": "billing", "send_notes": "never"}]


def test_config_reports_has_knowledge(client, db, tenant):
    from backend.models import KnowledgeSource

    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["has_knowledge"] is False
    db.add(KnowledgeSource(tenant_id=tenant.id, kind="link", title="Site", url="http://a.example", status="reading"))
    db.commit()
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["has_knowledge"] is False
    _note(db, tenant, "We open at nine.")
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["has_knowledge"] is True


def test_internal_search_is_scoped_and_guarded(client, db, tenant, monkeypatch):
    from backend.services.knowledge import providers
    from tests.conftest import make_tenant

    monkeypatch.setattr(providers, "question_embedder", lambda: _fake_embedder)
    other = make_tenant(db, name="Other", subdomain="other")
    _note(db, tenant, "The X-200 comes in stainless steel.")
    _note(db, other, "The X-200 secret other price list.")
    url = f"/internal/knowledge/{tenant.id}/search"
    assert client.get(url, params={"q": "X-200 stainless steel"}).status_code == 403
    body = client.get(url, params={"q": "X-200 stainless steel"}, headers=SECRET).json()
    assert [p["text"] for p in body["passages"]] == ["The X-200 comes in stainless steel."]
    assert set(body["passages"][0]) == {"text", "source", "locator", "kind"}
    assert body["passages"][0]["source"] == "Note" and body["passages"][0]["kind"] == "note"
    assert client.get(url, params={"q": "   "}, headers=SECRET).json() == {"passages": []}
    assert client.get("/internal/knowledge/99999/search", params={"q": "x"}, headers=SECRET).status_code == 404
    tenant.is_active = False
    db.commit()
    assert client.get(url, params={"q": "x"}, headers=SECRET).status_code == 404


def test_ingest_accepts_unanswered_questions_in_the_payload(client, tenant):
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET,
                       json=_ingest_payload(unanswered_questions=["a"] * 21))
    assert resp.status_code == 422


def test_internal_search_gives_up_on_a_slow_embedder_and_holds_no_connection(client, db, tenant, engine, monkeypatch):
    import asyncio
    import time

    from sqlalchemy import event

    from backend.services.knowledge import providers

    _note(db, tenant, "The X-200 comes in stainless steel.")
    tenant_id = tenant.id
    db.close()  # the test's own session must not be the one holding a connection
    out = {"n": 0}
    event.listen(engine, "checkout", lambda *a: out.__setitem__("n", out["n"] + 1))
    event.listen(engine, "checkin", lambda *a: out.__setitem__("n", out["n"] - 1))
    held = []

    async def slow(texts):
        held.append(out["n"])
        await asyncio.sleep(10)

    monkeypatch.setattr(providers, "question_embedder", lambda: slow)
    started = time.monotonic()
    resp = client.get(f"/internal/knowledge/{tenant_id}/search", params={"q": "X-200"}, headers=SECRET)
    assert resp.status_code == 503 and resp.json() == {"detail": "Knowledge search timed out"}
    assert time.monotonic() - started < 6  # gives up at ~2.5 s, well before the 10 s embedder; CI runners are slow
    assert held and held[0] == 0  # no pooled connection was checked out while the embedder ran


def test_internal_search_caps_passage_size(client, db, tenant, monkeypatch):
    from backend.services.knowledge import providers

    monkeypatch.setattr(providers, "question_embedder", lambda: _fake_embedder)
    _note(db, tenant, "stainless steel " + "x" * 5000)  # one 5,016-character chunk
    body = client.get(f"/internal/knowledge/{tenant.id}/search", params={"q": "stainless steel"}, headers=SECRET).json()
    assert len(body["passages"][0]["text"]) == 4000


def test_a_full_size_passage_reaches_the_call_whole(client, db, tenant, monkeypatch):
    from backend.services.knowledge import providers

    monkeypatch.setattr(providers, "question_embedder", lambda: _fake_embedder)
    text = ("stainless steel " * 188)[:3000]  # 375 words: a 400-word chunk of prose runs to about this
    _note(db, tenant, text)
    body = client.get(f"/internal/knowledge/{tenant.id}/search", params={"q": "stainless steel"}, headers=SECRET).json()
    assert len(text) == 3000 and body["passages"][0]["text"] == text



# ---- final fix pass B ----------------------------------------------------


def test_internal_search_scans_off_the_event_loop(client, db, tenant, monkeypatch):
    import asyncio

    from backend.services.knowledge import index, providers

    monkeypatch.setattr(providers, "question_embedder", lambda: _fake_embedder)
    _note(db, tenant, "The X-200 comes in stainless steel.")
    seen = []
    original = index.search_with_vector

    def spy(*args, **kwargs):
        try:
            asyncio.get_running_loop()
            seen.append("on the loop")
        except RuntimeError:
            seen.append("in a thread")
        return original(*args, **kwargs)

    monkeypatch.setattr(index, "search_with_vector", spy)
    body = client.get(f"/internal/knowledge/{tenant.id}/search", params={"q": "X-200 stainless steel"},
                      headers=SECRET).json()
    assert seen == ["in a thread"]
    assert [p["text"] for p in body["passages"]] == ["The X-200 comes in stainless steel."]


def test_a_calls_question_is_embedded_as_a_question(client, db, tenant, monkeypatch):
    from backend.services.knowledge import providers

    asked = []

    async def question_embedder(texts):
        asked.extend(texts)
        return await _fake_embedder(texts)

    def no_document_embedder():
        raise AssertionError("a call's lookup must not embed with the document embedder")

    monkeypatch.setattr(providers, "question_embedder", lambda: question_embedder)
    monkeypatch.setattr(providers, "document_embedder", no_document_embedder)
    _note(db, tenant, "The X-200 comes in stainless steel.")
    body = client.get(f"/internal/knowledge/{tenant.id}/search", params={"q": " X-200 stainless steel "},
                      headers=SECRET).json()
    assert asked == ["X-200 stainless steel"] and len(body["passages"]) == 1


def test_internal_config_carries_notes_minutes(client, db, tenant):
    body = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert body["meetings_notes_minutes"] == 60
    tenant.meetings_notes_minutes = 20
    db.commit()
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["meetings_notes_minutes"] == 20
    tenant.meetings_notes_minutes = 0  # until the meeting ends: not turned back into 60
    db.commit()
    assert client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["meetings_notes_minutes"] == 0
