"""Settings that used to be fixed in code: call timings per organisation, and the AI models for every call."""
import asyncio

import pytest

from backend.config import settings
from backend.models import AuditEvent
from telephony.call_session import Timing
from tests.test_call_session import FakeBridge, FakeTransferer, build

H = {"X-CSRF-Token": "test-csrf-token"}
INTERNAL = {"X-Internal-Secret": "test-internal-secret-123"}
CALL_HANDLING = {"ring_seconds": 40, "max_call_minutes": 20, "silence_prompt_seconds": 10, "silence_hangup_seconds": 45}


# ---------------------------------------------------------------- call handling, per organisation

def test_call_handling_starts_at_the_old_fixed_values(admin_client, tenant):
    body = admin_client.get(f"/api/tenants/{tenant.id}").json()
    assert {k: body[k] for k in CALL_HANDLING} == {
        "ring_seconds": 25, "max_call_minutes": 30, "silence_prompt_seconds": 15, "silence_hangup_seconds": 30}


def test_admins_change_call_handling_and_it_is_audited(admin_client, db, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json=CALL_HANDLING, headers=H)
    assert resp.status_code == 200
    assert {k: resp.json()[k] for k in CALL_HANDLING} == CALL_HANDLING
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="tenant.updated").all()
    assert event.details["changes"]["ring_seconds"] == [25, 40]


@pytest.mark.parametrize("body", [
    {"ring_seconds": 5}, {"ring_seconds": 121},          # an agent's phone rings 10 s to 2 min
    {"max_call_minutes": 1}, {"max_call_minutes": 121},  # 2 min to 2 h
    {"silence_prompt_seconds": 4}, {"silence_hangup_seconds": 9},
    {"ring_seconds": None}, {"ring_seconds": "40"},
])
def test_unworkable_call_timings_are_refused(admin_client, tenant, body):
    assert admin_client.put(f"/api/tenants/{tenant.id}", json=body, headers=H).status_code == 422


def test_meetings_settings_save_and_bounds(admin_client, tenant):
    body = admin_client.get(f"/api/tenants/{tenant.id}").json()
    assert (body["meetings_enabled"], body["meetings_max_people"]) == (False, 6)
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"meetings_enabled": True, "meetings_max_people": 8},
                            headers=H)
    assert resp.status_code == 200
    assert (resp.json()["meetings_enabled"], resp.json()["meetings_max_people"]) == (True, 8)
    for bad in (2, 11):
        assert admin_client.put(f"/api/tenants/{tenant.id}", json={"meetings_max_people": bad},
                                headers=H).status_code == 422
    body = admin_client.get(f"/api/tenants/{tenant.id}").json()
    assert (body["meetings_enabled"], body["meetings_max_people"]) == (True, 8)


def test_the_telephony_service_gets_the_call_timings_and_models(client, db, tenant):
    for field, value in CALL_HANDLING.items():
        setattr(tenant, field, value)
    db.commit()
    config = client.get(f"/internal/config/{tenant.id}", headers=INTERNAL).json()
    assert {k: config[k] for k in CALL_HANDLING} == CALL_HANDLING
    assert config["live_model"] == settings.gemini_live_model
    assert config["summary_model"] == settings.gemini_summary_model


def test_each_call_runs_on_its_organisations_timings():
    timing = Timing().for_call(CALL_HANDLING)
    assert (timing.ring_timeout, timing.max_call, timing.silence_prompt, timing.silence_hangup) == (40, 1200, 10, 45)
    assert Timing().for_call({}) == Timing()  # an older backend sends none: keep the defaults


async def test_an_agents_phone_rings_for_the_organisations_ring_time():
    bridge, transferer = FakeBridge(), FakeTransferer()
    session, _reader, _ = build(bridge, transferer=transferer, timing=Timing().for_call({"ring_seconds": 40}))
    task = asyncio.create_task(session.run())
    bridge.tool("request_warm_transfer", department="billing")
    await asyncio.wait_for(task, 3)
    assert transferer.ring_timeouts == [40]


# ---------------------------------------------------------------- AI models, for the platform

def test_models_start_as_the_env_values(super_admin_client):
    body = super_admin_client.get("/api/system/ai-models").json()
    assert body == {"live_model": settings.gemini_live_model, "summary_model": settings.gemini_summary_model,
                    "summary_fallback_model": settings.gemini_summary_fallback_model or None}


def test_super_admins_change_the_models_for_every_call(super_admin_client, client, db, tenant):
    new = {"live_model": "gemini-3.9-live", "summary_model": "gemini-3.6-flash", "summary_fallback_model": None}
    resp = super_admin_client.put("/api/system/ai-models", json=new, headers=H)
    assert resp.status_code == 200 and resp.json() == new
    config = client.get(f"/internal/config/{tenant.id}", headers=INTERNAL).json()
    assert (config["live_model"], config["summary_model"], config["summary_fallback_model"]) == (
        "gemini-3.9-live", "gemini-3.6-flash", None)
    status = super_admin_client.get("/api/system/status").json()
    assert (status["live_model"], status["summary_model"]) == ("gemini-3.9-live", "gemini-3.6-flash")
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="settings.ai_models_updated").all()
    assert event.details["after"]["live_model"] == "gemini-3.9-live"


@pytest.mark.parametrize("body", [
    {"live_model": "", "summary_model": "gemini-3.5-flash", "summary_fallback_model": None},
    {"live_model": "Gemini Live!", "summary_model": "gemini-3.5-flash", "summary_fallback_model": None},
    {"live_model": "gemini-3.8-live", "summary_model": "gemini-3.5-flash"},  # every field, every time
])
def test_bad_model_names_are_refused(super_admin_client, body):
    assert super_admin_client.put("/api/system/ai-models", json=body, headers=H).status_code == 422


def test_only_super_admins_change_the_models(admin_client):
    assert admin_client.get("/api/system/ai-models").status_code == 403


def test_calls_use_the_models_the_backend_sends():
    from telephony.server import build_service

    config = {"tenant_id": 1, "tenant_name": "Acme", "ai_persona_prompt": "Be kind.", "ai_fallback_extension": "100",
              "department_extensions": {}, "live_model": "gemini-3.9-live"}
    assert build_service().bridge_factory(config).model == "gemini-3.9-live"
    assert build_service().bridge_factory({**config, "live_model": None}).model == settings.gemini_live_model


def test_meetings_notes_minutes_save_and_bounds(admin_client, tenant):
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["meetings_notes_minutes"] == 60
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"meetings_notes_minutes": 30}, headers=H)
    assert resp.status_code == 200 and resp.json()["meetings_notes_minutes"] == 30
    for bad in (9, 61):
        assert admin_client.put(f"/api/tenants/{tenant.id}", json={"meetings_notes_minutes": bad},
                                headers=H).status_code == 422
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["meetings_notes_minutes"] == 30
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"meetings_notes_minutes": 0}, headers=H)
    assert resp.status_code == 200 and resp.json()["meetings_notes_minutes"] == 0  # until the meeting ends
