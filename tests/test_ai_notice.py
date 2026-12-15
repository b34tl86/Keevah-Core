"""The AI notice every call opens with: its wording rules, its recording on disk, the routes, the health check, the
telephony side that plays it, that wording alone can't turn it off, and the ai_notice_enabled switch that can."""
import asyncio
import io
import logging
import os
import re
import time
import uuid
import wave
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import sessionmaker

from backend.config import settings
from backend.models import AuditEvent, Tenant, UserRole
from backend.schemas.internal import TelephonyConfig
from backend.schemas.tenant import TenantUpdate
from backend.services import ai_models, ai_notice, system_status
from telephony import notice
from telephony.audio import ASTERISK_RATE, GEMINI_OUTPUT_RATE
from telephony.audiosocket import KIND_AUDIO, KIND_HANGUP, KIND_UUID, encode_frame
from telephony.service import TelephonyService
from tests.conftest import authenticate, make_tenant, make_user
from tests.test_call_session import FakeBridge, FakeTransferer
from tests.test_service import CONFIG, ENV, FAST, Backend, no_summary

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}
PCM_24K = b"\x10\x00" * 4800  # 0.2 s at 24 kHz, 16-bit mono
DEFAULT_TEST_CORP = "Hello, you're through to the AI assistant at Test Corp. This call is transcribed."
PLACEHOLDER_ERROR = "Only {receptionist_name} and {organisation} can be filled in."
LENGTH_ERROR = "The notice can be up to 240 characters."
AI_ERROR = "The notice must say the caller is speaking with an AI."
TRANSCRIBED_ERROR = "The notice must say the call is transcribed or recorded."
ONE_LINE_ERROR = "The notice must fit on one line."
GOOD = "You're through to {organisation}'s AI receptionist. Calls are recorded."


def org(**fields) -> SimpleNamespace:
    """An organisation as far as the notice cares: its name, receptionist name, wording and voice."""
    return SimpleNamespace(**{"id": 1, "name": "Acme", "receptionist_name": None, "ai_notice_template": None,
                              "ai_voice": "Aoede", **fields})


def live_model() -> str:
    return ai_models.defaults().live_model


@pytest.fixture
def synth(monkeypatch):
    """Gemini's speech, faked: records what it was asked to say, in which voice, with which model."""
    calls: list[tuple[str, str, str]] = []

    async def fake(text: str, voice: str, model: str) -> bytes:
        calls.append((text, voice, model))
        return PCM_24K

    monkeypatch.setattr(ai_notice, "_synthesize", fake)
    return calls


def notice_route(tenant) -> str:
    return f"/api/tenants/{tenant.id}/ai-notice"


# ------------------------------------------------------------------ wording


def test_default_wording_with_and_without_name():
    assert ai_notice.DEFAULT == ("Hello, you're through to {receptionist_name}, the AI assistant at {organisation}. "
                                 "This call is transcribed.")
    assert ai_notice.DEFAULT_NO_NAME == "Hello, you're through to the AI assistant at {organisation}. This call is transcribed."
    assert ai_notice.render(org(receptionist_name="Sarah")) == (
        "Hello, you're through to Sarah, the AI assistant at Acme. This call is transcribed.")
    assert ai_notice.fill(ai_notice.DEFAULT, "Harbourline Logistics", "Keeva") == (
        "Hello, you're through to Keeva, the AI assistant at Harbourline Logistics. This call is transcribed.")
    for no_name in (None, "", "   "):
        assert ai_notice.render(org(receptionist_name=no_name)) == (
            "Hello, you're through to the AI assistant at Acme. This call is transcribed.")
    assert ai_notice.render(org(ai_notice_template=GOOD)) == "You're through to Acme's AI receptionist. Calls are recorded."


@pytest.mark.parametrize("apostrophe", ["'", "\u2019"])
def test_saved_wording_possessive_follows_the_rule(apostrophe):
    saved = "{organisation}" + apostrophe + "s AI assistant. This call is recorded."
    assert ai_notice.fill(saved, "Harbourline Logistics", None).startswith("Harbourline Logistics' AI assistant")
    assert ai_notice.fill(saved, "Acme", None).startswith("Acme's AI assistant")
    assert ai_notice.fill(saved, "BLISS ", None).startswith("BLISS' AI assistant")
    assert ai_notice.render(org(name="Harbourline Logistics", ai_notice_template=saved)).startswith(
        "Harbourline Logistics' AI assistant")


def test_template_requires_ai_and_transcription():
    assert ai_notice.validate(GOOD, org()) is None
    assert ai_notice.validate("You're through to {organisation}'s assistant. Calls are recorded.", org()) == AI_ERROR
    # The word, not two letters inside another one, and in capitals.
    assert ai_notice.validate("Our assistant SAID hello. Calls are recorded.", org()) == AI_ERROR
    assert ai_notice.validate("You're speaking with an ai. Calls are recorded.", org()) == AI_ERROR
    assert ai_notice.validate("You're speaking with Acme's AI.", org()) == TRANSCRIBED_ERROR
    for said in ("This call is TRANSCRIBED.", "We keep a transcript.", "Calls are Recorded.", "We record calls."):
        assert ai_notice.validate(f"You're speaking with an AI. {said}", org()) is None, said
    # The organisation's own name doesn't say it for the wording.
    assert ai_notice.validate("Welcome to {organisation}. Calls are recorded.", org(name="AI Labs")) == AI_ERROR
    assert ai_notice.validate("Welcome to {organisation}'s AI.", org(name="Record Shop")) == TRANSCRIBED_ERROR
    for line_break in ("\n", "\r", " ", "\x85"):
        assert ai_notice.validate(f"You're speaking with an AI.{line_break}Calls are recorded.", org()) == ONE_LINE_ERROR


@pytest.mark.parametrize("wording", [
    "Hi {name}.", "Hi {receptionist}.", "{organisation.__class__}", "{organisation.__init__.__globals__}", "{0}",
    "{}", "{organisation!r}", "{organisation:>300}", "{{organisation}}", "Curly { brace", "Curly } brace",
    "{receptionist_name", "organisation}", "{ organisation }", "{Organisation}",
])
def test_unknown_placeholder_refused(wording, admin_client, db, tenant):
    template = f"{wording} You're speaking with an AI, and calls are recorded."
    assert ai_notice.validate(template, org()) == PLACEHOLDER_ERROR
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": template}, headers=H)
    assert resp.status_code == 422 and resp.json()["detail"] == PLACEHOLDER_ERROR
    db.expire_all()
    assert db.get(Tenant, tenant.id).ai_notice_template is None
    # A broken wording that reached the database another way never breaks a call: the default is said.
    assert ai_notice.render(org(ai_notice_template=template)) == (
        "Hello, you're through to the AI assistant at Acme. This call is transcribed.")


def test_names_are_filled_in_as_plain_text():
    """Braces in an organisation's or receptionist's name are words, never more placeholders or format fields."""
    tricky = org(name="Acme {receptionist_name} {0} {organisation.__class__}", receptionist_name="Sarah")
    assert ai_notice.render(tricky) == ("Hello, you're through to Sarah, the AI assistant at Acme {receptionist_name} "
                                        "{0} {organisation.__class__}. This call is transcribed.")
    assert ai_notice.render(org(name="Back\\1slash \\g<0>")) == (
        "Hello, you're through to the AI assistant at Back\\1slash \\g<0>. This call is transcribed.")
    # Only the two placeholders are ever filled in: anything else in braces stays as it is, and nothing is looked up.
    assert ai_notice.fill("{organisation} {0} {} {organisation.__class__} {{organisation}} {receptionist_name:>9}",
                          "Acme", "Sarah") == "Acme {0} {} {organisation.__class__} {Acme} {receptionist_name:>9}"
    # The notice is always spoken (and put in the AI's instructions) as one line.
    assert ai_notice.render(org(name="Acme\nLtd")) == "Hello, you're through to the AI assistant at Acme Ltd. This call is transcribed."


def test_rendered_length_checked_at_save(admin_client, super_admin_client, db, tenant):
    wording = "{organisation}: you're speaking with an AI assistant, and this call is recorded."
    assert ai_notice.validate(wording, org()) is None
    assert ai_notice.validate(wording, org(name="L" * 200)) == LENGTH_ERROR
    filler = "You're speaking with an AI and this call is recorded."
    exact = filler + " " + "x" * (240 - len(filler) - 1)
    assert len(exact) == 240 and ai_notice.validate(exact, org()) is None
    assert ai_notice.validate(exact + "x", org()) == LENGTH_ERROR
    # A receptionist name counts as the longest one allowed (40), so setting a name later can't push it over.
    named = "This is {receptionist_name}, an AI. Recorded. " + "x" * 200  # 229 with "Al"; 267 with 40 characters
    assert ai_notice.validate(named, org(receptionist_name="Al")) == LENGTH_ERROR
    assert ai_notice.validate(named[:-30], org(receptionist_name="Al")) is None  # 237 with 40 characters

    # Through the API, with the organisation's current name.
    super_admin_client.put(f"/api/tenants/{tenant.id}", json={"name": "L" * 200}, headers=H)
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": wording}, headers=H)
    assert resp.status_code == 422 and resp.json()["detail"] == LENGTH_ERROR
    db.expire_all()
    assert db.get(Tenant, tenant.id).ai_notice_template is None

    # Saved while it fitted, then the organisation renamed: calls fall back to the default wording, never silence.
    super_admin_client.put(f"/api/tenants/{tenant.id}", json={"name": "Test Corp"}, headers=H)
    assert admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": wording}, headers=H).status_code == 200
    assert super_admin_client.put(f"/api/tenants/{tenant.id}", json={"name": "L" * 200}, headers=H).status_code == 200
    db.expire_all()
    assert ai_notice.render(db.get(Tenant, tenant.id)) == (
        f"Hello, you're through to the AI assistant at {'L' * 200}. This call is transcribed.")


def test_template_with_name_but_no_name_falls_back_to_default(admin_client, db, tenant):
    wording = "This is {receptionist_name} at {organisation}, an AI assistant. Calls are recorded."
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": wording}, headers=H)
    assert resp.status_code == 200 and resp.json()["ai_notice_template"] == wording  # a name may come later
    assert admin_client.get(notice_route(tenant)).json()["text"] == DEFAULT_TEST_CORP
    admin_client.put(f"/api/tenants/{tenant.id}", json={"receptionist_name": "Sarah"}, headers=H)
    assert admin_client.get(notice_route(tenant)).json()["text"] == (
        "This is Sarah at Test Corp, an AI assistant. Calls are recorded.")


# ------------------------------------------------------------------ the recording


def test_first_call_after_the_wording_change_still_opens_with_the_notice(tmp_path, monkeypatch):
    """The v1.0.0 default was recorded under its own key. The new default has another key with no recording yet,
    so the telephony service finds nothing to play and the AI says the notice (the not-yet-recorded path)."""
    from telephony import notice as telephony_notice

    monkeypatch.setattr(settings, "ai_notice_dir", str(tmp_path))
    model = live_model()
    old_key = ai_notice.key("Hello, you're through to Acme's AI assistant. This call is transcribed.", "Aoede", model)
    (tmp_path / f"{old_key}.pcm").write_bytes(PCM_24K)
    new = ai_notice.for_tenant(org(), model)
    assert new.key != old_key
    assert not ai_notice.audio_ready(new.key)
    assert telephony_notice.load(new.key, tmp_path) is None
    assert new.text  # the config still carries the text, which the AI then says word for word


def test_key_changes_with_text_voice_model(tmp_path, monkeypatch):
    text = "You're through to Acme's AI. Calls are recorded."
    key = ai_notice.key(text, "Aoede", "model-a")
    assert re.fullmatch(r"[0-9a-f]{64}", key) and key == ai_notice.key(text, "Aoede", "model-a")
    others = {ai_notice.key(text + " ", "Aoede", "model-a"), ai_notice.key(text, "Kore", "model-a"),
              ai_notice.key(text, "Aoede", "model-b")}
    assert key not in others and len(others) == 3
    assert ai_notice.key("ab", "c", "m") != ai_notice.key("a", "bc", "m")  # fields can't run into each other
    monkeypatch.setattr(settings, "ai_notice_dir", str(tmp_path))
    assert ai_notice.path(key) == tmp_path / f"{key}.pcm"
    for bad in ("../../etc/passwd", "", key.upper(), key + "0", f"{key}/x"):
        with pytest.raises(ValueError):
            ai_notice.path(bad)


async def test_ensure_audio_atomic_and_locked(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "ai_notice_dir", str(tmp_path / "notices"))
    text, recorded, release = "You're through to Acme's AI. Calls are recorded.", [], asyncio.Event()

    async def slow(text: str, voice: str, model: str) -> bytes:
        recorded.append(text)
        await release.wait()
        return PCM_24K

    monkeypatch.setattr(ai_notice, "_synthesize", slow)
    target = ai_notice.path(ai_notice.key(text, "Aoede", "model-a"))
    swaps = []
    real_replace = os.replace

    def watching_replace(src, dst):
        swaps.append((os.path.dirname(src) == str(target.parent), target.exists(), Path(src).read_bytes()))
        real_replace(src, dst)

    monkeypatch.setattr(ai_notice.os, "replace", watching_replace)
    first = asyncio.create_task(ai_notice.ensure_audio(text, "Aoede", "model-a"))
    second = asyncio.create_task(ai_notice.ensure_audio(text, "Aoede", "model-a"))
    await asyncio.sleep(0.02)
    assert recorded == [text] and not target.exists()
    release.set()
    assert await first == target and await second == target
    assert recorded == [text]  # one recording for both
    # Written whole beside it, then swapped in: a reader never sees half a file.
    assert swaps == [(True, False, PCM_24K)]
    assert target.read_bytes() == PCM_24K
    assert [p.name for p in target.parent.iterdir()] == [target.name]

    # A write that fails leaves nothing behind, and nothing is remembered as done.
    def full_disk(src, dst):
        raise OSError("No space left on device")

    monkeypatch.setattr(ai_notice.os, "replace", full_disk)
    other = "Another AI notice. Calls are recorded."
    assert await ai_notice.ensure_audio(other, "Aoede", "model-a") is None
    assert [p.name for p in target.parent.iterdir()] == [target.name]
    monkeypatch.setattr(ai_notice.os, "replace", real_replace)
    assert await ai_notice.ensure_audio(other, "Aoede", "model-a") is not None
    assert recorded == [text, other, other]


async def test_a_failed_or_empty_recording_is_not_saved(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(settings, "ai_notice_dir", str(tmp_path))

    async def busy(text, voice, model):
        raise RuntimeError("503 high demand")

    async def silent(text, voice, model):
        return b""

    for broken in (busy, silent):
        monkeypatch.setattr(ai_notice, "_synthesize", broken)
        with caplog.at_level(logging.WARNING, logger="backend.services.ai_notice"):
            assert await ai_notice.ensure_audio("An AI notice. Recorded.", "Aoede", "m") is None
    assert list(tmp_path.iterdir()) == []
    assert "high demand" not in caplog.text  # the provider's message stays out of the log


def test_rerender_on_change(admin_client, super_admin_client, db, tenant, synth):
    model = live_model()
    url = f"/api/tenants/{tenant.id}"

    def ready() -> bool:
        return admin_client.get(notice_route(tenant)).json()["audio_ready"]

    assert not ready()
    admin_client.put(url, json={"ai_notice_template": GOOD}, headers=H)
    assert synth[-1] == ("You're through to Test Corp's AI receptionist. Calls are recorded.", "Aoede", model)
    assert ready()
    admin_client.put(url, json={"ai_notice_template": None, "receptionist_name": "Sarah"}, headers=H)
    assert synth[-1] == ("Hello, you're through to Sarah, the AI assistant at Test Corp. This call is transcribed.",
                         "Aoede", model)
    admin_client.put(url, json={"ai_voice": "Kore"}, headers=H)
    assert synth[-1][1:] == ("Kore", model) and ready()
    super_admin_client.put(url, json={"name": "Globex"}, headers=H)
    assert synth[-1][0] == "Hello, you're through to Sarah, the AI assistant at Globex. This call is transcribed."
    assert ready()

    count = len(synth)
    admin_client.put(url, json={"ring_seconds": 40}, headers=H)  # nothing the notice depends on
    assert len(synth) == count

    # The live model is everyone's: every active organisation is recorded again, none twice.
    other = make_tenant(db, name="Initech", subdomain="initech")
    closed = make_tenant(db, name="Gone Ltd", subdomain="gone")
    closed.is_active = False
    db.commit()
    models = {"live_model": "gemini-9.9-live", "summary_model": "gemini-3.5-flash", "summary_fallback_model": None}
    assert super_admin_client.put("/api/system/ai-models", json=models, headers=H).status_code == 200
    redone = synth[count:]
    assert sorted(t for t, _, m in redone if m == "gemini-9.9-live") == sorted([
        "Hello, you're through to Sarah, the AI assistant at Globex. This call is transcribed.",
        "Hello, you're through to the AI assistant at Initech. This call is transcribed."])
    assert not any("Gone Ltd" in t for t, _, _ in synth)
    assert other.id and ready()

    # A new organisation is recorded as soon as it is created.
    from tests.test_tenants_router import NEW_TENANT

    assert super_admin_client.post("/api/tenants", json=NEW_TENANT, headers=H).status_code == 201
    assert synth[-1] == ("Hello, you're through to the AI assistant at New Corp. This call is transcribed.", "Aoede",
                         "gemini-9.9-live")


async def test_every_active_organisation_is_recorded_at_start_up(engine, synth, tmp_path, monkeypatch):
    factory = sessionmaker(bind=engine)
    with factory() as db:
        make_tenant(db, name="Acme", subdomain="acme")
        make_tenant(db, name="Globex", subdomain="globex")
        closed = make_tenant(db, name="Gone Ltd", subdomain="gone")
        closed.is_active = False
        db.commit()
    (job,) = ai_notice.jobs(factory)
    assert job.name == "ai_notice" and job.every == timedelta(hours=1)  # at start-up, then hourly retries
    await job.run()
    assert sorted(t for t, _, _ in synth) == [
        "Hello, you're through to the AI assistant at Acme. This call is transcribed.",
        "Hello, you're through to the AI assistant at Globex. This call is transcribed."]
    await job.run()
    assert len(synth) == 2  # already recorded: nothing to do

    # The app's start-up registers it with the scheduler.
    from backend import main
    from backend.services.scheduler import Scheduler

    sched = Scheduler(factory, lock_path=tmp_path / "s.lock")

    async def no_run() -> bool:
        return True

    monkeypatch.setattr(sched, "start", no_run)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", factory)
    with TestClient(main.create_app()):
        pass
    assert {j.name: j.every for j in sched.jobs}["ai_notice"] == timedelta(hours=1)


async def test_old_recordings_are_tidied_up(engine, synth, monkeypatch):
    """Earlier wordings leave files; ones no organisation uses go after a day."""
    factory = sessionmaker(bind=engine)
    with factory() as db:
        make_tenant(db, name="Acme", subdomain="acme")
    folder = ai_notice.path("0" * 64).parent
    folder.mkdir(parents=True, exist_ok=True)
    stale, fresh, stray = folder / f"{'a' * 64}.pcm", folder / f"{'b' * 64}.pcm", folder / ".abc-123.part"
    unrelated = folder / "README.txt"
    for f in (stale, fresh, stray, unrelated):
        f.write_bytes(b"x")
    day_ago = time.time() - 25 * 3600
    for f in (stale, stray, unrelated):
        os.utime(f, (day_ago, day_ago))
    (job,) = ai_notice.jobs(factory)
    await job.run()
    names = {p.name for p in folder.iterdir()}
    assert stale.name not in names and stray.name not in names
    assert {fresh.name, unrelated.name} <= names
    current = ai_notice.key("Hello, you're through to the AI assistant at Acme. This call is transcribed.", "Aoede",
                            live_model())
    assert f"{current}.pcm" in names
    old = time.time() - 48 * 3600
    os.utime(folder / f"{current}.pcm", (old, old))
    await job.run()
    assert f"{current}.pcm" in {p.name for p in folder.iterdir()}  # in use: kept however old


async def test_tidying_keeps_a_wording_put_back_while_the_job_ran(engine, monkeypatch):
    factory = sessionmaker(bind=engine)
    with factory() as db:
        acme = make_tenant(db, name="Acme", subdomain="acme")
        acme.ai_notice_template = "You're speaking with Acme's AI, and calls are recorded."
        db.commit()
        acme_id = acme.id
    earlier = ai_notice.path(ai_notice.key("You're through to Acme's AI receptionist. Calls are recorded.", "Aoede",
                                           live_model()))
    earlier.parent.mkdir(parents=True, exist_ok=True)
    earlier.write_bytes(PCM_24K)
    two_days_ago = time.time() - 48 * 3600
    os.utime(earlier, (two_days_ago, two_days_ago))

    async def meanwhile(text, voice, model):
        with factory() as db:  # an admin puts the earlier wording back while the new one is being recorded
            db.get(Tenant, acme_id).ai_notice_template = GOOD
            db.commit()
        return PCM_24K

    monkeypatch.setattr(ai_notice, "_synthesize", meanwhile)
    (job,) = ai_notice.jobs(factory)
    await job.run()
    assert earlier.exists()  # in use again, so kept however old


def test_relative_notice_folder_is_anchored_at_the_project_root(tmp_path, monkeypatch):
    """The backend and the telephony service must find the same folder whatever directory each was started in."""
    from backend import config

    root = Path(config.__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)
    assert config.Settings(ai_notice_dir="data/ai-notice").ai_notice_dir == str(root / "data" / "ai-notice")
    assert config.Settings().ai_notice_dir == str(root / "data" / "ai-notice")  # the default too
    elsewhere = tmp_path / "notices"
    assert config.Settings(ai_notice_dir=str(elsewhere)).ai_notice_dir == str(elsewhere)


# ------------------------------------------------------------------ routes


def test_ai_notice_route_reports_text_default_and_audio(admin_client, super_admin_client, viewer_client, db, tenant,
                                                         synth):
    body = admin_client.get(notice_route(tenant)).json()
    assert body == {"enabled": True, "text": DEFAULT_TEST_CORP, "is_default": True, "audio_ready": False,
                    "problem": None}
    asyncio.run(ai_notice.ensure_audio(DEFAULT_TEST_CORP, "Aoede", live_model()))
    assert admin_client.get(notice_route(tenant)).json()["audio_ready"] is True
    admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": GOOD}, headers=H)
    body = admin_client.get(notice_route(tenant)).json()
    assert body == {"enabled": True, "text": "You're through to Test Corp's AI receptionist. Calls are recorded.",
                    "is_default": False, "audio_ready": True, "problem": None}
    assert super_admin_client.get(notice_route(tenant)).status_code == 200
    assert viewer_client.get(notice_route(tenant)).status_code == 403
    other = make_tenant(db, name="Globex", subdomain="globex")
    assert admin_client.get(notice_route(other)).status_code == 404
    assert admin_client.post(f"{notice_route(other)}/preview", json={"template": None}, headers=H).status_code == 404


def test_the_route_says_why_a_saved_wording_falls_back(admin_client, super_admin_client, tenant):
    admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": GOOD}, headers=H)
    assert admin_client.get(notice_route(tenant)).json()["problem"] is None
    super_admin_client.put(f"/api/tenants/{tenant.id}", json={"name": "L" * 200}, headers=H)  # now it doesn't fit
    body = admin_client.get(notice_route(tenant)).json()
    assert body["problem"] == LENGTH_ERROR and body["is_default"] is False
    assert body["text"] == f"Hello, you're through to the AI assistant at {'L' * 200}. This call is transcribed."
    admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": None}, headers=H)
    assert admin_client.get(notice_route(tenant)).json()["problem"] is None  # the default always works


def test_saved_wording_is_audited(admin_client, db, tenant):
    admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": f"  {GOOD}  "}, headers=H)
    db.expire_all()
    assert db.get(Tenant, tenant.id).ai_notice_template == GOOD  # trimmed
    (event,) = db.query(AuditEvent).filter_by(action="tenant.ai_notice_changed").all()
    assert event.tenant_id == tenant.id and event.details == {"before": None, "after": GOOD}
    assert not db.query(AuditEvent).filter_by(action="tenant.updated").count()  # only under its own name
    admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": GOOD}, headers=H)
    admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": ""}, headers=H)
    db.expire_all()
    events = db.query(AuditEvent).filter_by(action="tenant.ai_notice_changed").order_by(AuditEvent.id).all()
    assert [e.details for e in events] == [{"before": None, "after": GOOD}, {"before": GOOD, "after": None}]


def test_preview_validates_and_rate_limited(app, admin_client, viewer_client, db, tenant, synth):
    url = f"{notice_route(tenant)}/preview"
    bad = admin_client.post(url, json={"template": "Hello there. Calls are recorded."}, headers=H)
    assert bad.status_code == 422 and bad.json()["detail"] == AI_ERROR
    assert admin_client.post(url, json={"template": "{0} AI, recorded."}, headers=H).json()["detail"] == PLACEHOLDER_ERROR
    assert synth == []  # checked before anything is recorded

    ok = admin_client.post(url, json={"template": GOOD}, headers=H)
    assert ok.status_code == 200 and ok.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(ok.content)) as wav:
        assert (wav.getframerate(), wav.getsampwidth(), wav.getnchannels()) == (24000, 2, 1)
        assert wav.readframes(wav.getnframes()) == PCM_24K
    assert synth == [("You're through to Test Corp's AI receptionist. Calls are recorded.", "Aoede", live_model())]
    assert admin_client.post(url, json={"template": None}, headers=H).status_code == 200
    assert synth[-1][0] == DEFAULT_TEST_CORP
    db.expire_all()
    assert db.get(Tenant, tenant.id).ai_notice_template is None  # listening never saves

    # At most 10 a minute per person (4 used so far, failures included).
    statuses = [admin_client.post(url, json={"template": None}, headers=H).status_code for _ in range(7)]
    assert statuses == [200] * 6 + [429]
    colleague = authenticate(TestClient(app), make_user(db, "admin2@test.com", UserRole.admin, tenant))
    assert colleague.post(url, json={"template": None}, headers=H).status_code == 200  # someone else isn't held up
    assert viewer_client.post(url, json={"template": None}, headers=H).status_code == 403


def test_a_draft_preview_isnt_kept(admin_client, tenant, synth):
    """Only what calls can play (the saved wording, or the default) is kept; a draft is spoken and forgotten."""
    url = f"{notice_route(tenant)}/preview"
    folder = ai_notice.path("0" * 64).parent
    draft = "Hi, {organisation}'s AI here. Calls are recorded."
    for _ in range(2):
        resp = admin_client.post(url, json={"template": draft}, headers=H)
        assert resp.status_code == 200 and resp.headers["content-type"] == "audio/wav"
    assert [t for t, _, _ in synth] == ["Hi, Test Corp's AI here. Calls are recorded."] * 2  # nothing was kept
    assert not folder.exists() or list(folder.iterdir()) == []

    assert admin_client.post(url, json={"template": None}, headers=H).status_code == 200
    assert ai_notice.audio_ready(ai_notice.key(DEFAULT_TEST_CORP, "Aoede", live_model()))  # the default: kept
    admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": GOOD}, headers=H)  # recorded on save
    count = len(synth)
    assert admin_client.post(url, json={"template": GOOD}, headers=H).status_code == 200
    assert len(synth) == count  # the saved wording's recording is the one played
    assert not [p for p in folder.iterdir() if p.name.endswith(".part")]


def test_preview_says_plainly_when_gemini_cant_speak(admin_client, tenant, monkeypatch):
    async def busy(text, voice, model):
        raise RuntimeError("503")

    monkeypatch.setattr(ai_notice, "_synthesize", busy)
    resp = admin_client.post(f"{notice_route(tenant)}/preview", json={"template": None}, headers=H)
    assert resp.status_code == 503
    assert resp.json()["detail"] == "The notice can't be played right now. Try again in a moment."


# ------------------------------------------------------------------ system health


def test_health_warns_when_notice_audio_missing(super_admin_client, db, tenant, synth, monkeypatch):
    async def telephony_unasked():  # the page's other checks would knock on whatever listens on this machine
        return system_status.Check("telephony", "Telephony service", "ok", "Not asked in this test")

    monkeypatch.setattr(system_status, "check_telephony", telephony_unasked)
    make_tenant(db, name="Globex", subdomain="globex")
    closed = make_tenant(db, name="Gone Ltd", subdomain="gone")
    closed.is_active = False
    db.commit()
    check = system_status.check_ai_notice(db)
    assert (check.name, check.label, check.status) == ("ai_notice", "AI notice audio", "warning")
    assert "AI notice audio missing for Test Corp" in check.detail
    assert "AI notice audio missing for Globex" in check.detail and "Gone Ltd" not in check.detail

    asyncio.run(ai_notice.ensure_audio(DEFAULT_TEST_CORP, "Aoede", live_model()))
    check = system_status.check_ai_notice(db)
    assert "Test Corp" not in check.detail and "AI notice audio missing for Globex" in check.detail

    asyncio.run(ai_notice.ensure_audio("Hello, you're through to the AI assistant at Globex. This call is transcribed.",
                                       "Aoede", live_model()))
    status = super_admin_client.get("/api/system/status").json()
    (shown,) = [c for c in status["checks"] if c["name"] == "ai_notice"]
    assert shown["status"] == "ok"


# ------------------------------------------------------------------ always on


def test_wording_alone_cannot_be_turned_off(app, admin_client, client, db, tenant):
    """Emptying the wording falls back to the standard notice; it never means "say nothing"."""
    for empty in (None, "", "   "):
        resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_template": empty}, headers=H)
        assert resp.status_code == 200 and resp.json()["ai_notice_template"] is None
        db.expire_all()
        assert ai_notice.render(db.get(Tenant, tenant.id)) == DEFAULT_TEST_CORP
        config = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
        assert config["ai_notice_text"] == DEFAULT_TEST_CORP
        assert config["ai_notice_key"] == ai_notice.key(DEFAULT_TEST_CORP, "Aoede", live_model())

    # Only ai_notice_enabled turns the notice off; nothing else does.
    assert {f for f in TenantUpdate.model_fields if "notice" in f} == {"ai_notice_template", "ai_notice_enabled"}
    for attempt in ({"ai_notice": False}, {"ai_notice_template": False}, {"ai_notice_template": 0},
                    {"ai_notice_enabled": None}):
        assert admin_client.put(f"/api/tenants/{tenant.id}", json=attempt, headers=H).status_code == 422
    # And no route does: the notice's own routes only read it and play it.
    routes = {(path, frozenset(methods)) for path, methods in app.openapi()["paths"].items() if "notice" in path}
    assert routes == {("/api/tenants/{tenant_id}/ai-notice", frozenset({"get"})),
                      ("/api/tenants/{tenant_id}/ai-notice/preview", frozenset({"post"}))}


def test_ai_notice_enabled_turns_it_off(admin_client, client, db, tenant):
    """The one switch that does turn it off: calls get no notice text or key at all."""
    assert tenant.ai_notice_enabled is True  # on by default

    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_enabled": False}, headers=H)
    assert resp.status_code == 200 and resp.json()["ai_notice_enabled"] is False
    assert admin_client.get(notice_route(tenant)).json()["enabled"] is False

    config = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert config["ai_notice_text"] is None and config["ai_notice_key"] is None
    # The schema accepts a call config with neither, but still refuses an empty (as opposed to absent) notice text.
    TelephonyConfig(**{**config, "ai_notice_text": None, "ai_notice_key": None})
    with pytest.raises(ValidationError):
        TelephonyConfig(**{**config, "ai_notice_text": ""})

    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"ai_notice_enabled": True}, headers=H)
    assert resp.status_code == 200 and resp.json()["ai_notice_enabled"] is True
    config = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert config["ai_notice_text"] == DEFAULT_TEST_CORP
    assert config["ai_notice_key"] == ai_notice.key(DEFAULT_TEST_CORP, "Aoede", live_model())


# ------------------------------------------------------------------ the telephony side


def _pcm_file(folder, key: str, pcm: bytes = PCM_24K):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{key}.pcm").write_bytes(pcm)


def test_load_resamples_to_phone_audio_and_caches(tmp_path):
    key = ai_notice.key("A notice", "Aoede", "m")
    _pcm_file(tmp_path, key)
    audio = notice.load(key, tmp_path)
    expected = len(PCM_24K) * ASTERISK_RATE // GEMINI_OUTPUT_RATE
    assert expected <= len(audio) <= expected + 2 * ASTERISK_RATE // 50  # 8 kHz, its last samples kept
    assert len(audio) % 2 == 0
    (tmp_path / f"{key}.pcm").unlink()
    assert notice.load(key, tmp_path) == audio  # remembered: a call doesn't wait on the disk or the resampler
    assert notice.load(key, tmp_path / "elsewhere") is None  # per folder


def test_load_refuses_bad_keys_and_missing_or_oversized_files(tmp_path):
    key = ai_notice.key("Another notice", "Aoede", "m")
    assert notice.load(key, tmp_path) is None
    assert notice.load(None, tmp_path) is None
    (tmp_path / "secret.pcm").write_bytes(PCM_24K)
    for bad in ("../secret", "secret", key.upper(), f"{key}/../secret", ""):
        assert notice.load(bad, tmp_path) is None
    _pcm_file(tmp_path, key, b"")
    assert notice.load(key, tmp_path) is None
    big = ai_notice.key("A huge notice", "Aoede", "m")
    _pcm_file(tmp_path, big, bytes(notice.MAX_BYTES + 2))
    assert notice.load(big, tmp_path) is None


async def _one_call(service: TelephonyService) -> list[tuple[int, bytes]]:
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    audio_port = servers[1].sockets[0].getsockname()[1]
    call_uuid = (await service.register(ENV))["CALL_UUID"]
    reader, writer = await asyncio.open_connection("127.0.0.1", audio_port)
    writer.write(encode_frame(KIND_UUID, uuid.UUID(call_uuid).bytes))
    await writer.drain()
    await asyncio.sleep(0.2)
    writer.write(encode_frame(KIND_HANGUP))
    await writer.drain()
    data = await asyncio.wait_for(reader.read(), 3)
    writer.close()
    for s in servers:
        s.close()
        await s.wait_closed()
    frames, i = [], 0
    while i + 3 <= len(data):
        kind, length = data[i], int.from_bytes(data[i + 1:i + 3], "big")
        frames.append((kind, data[i + 3:i + 3 + length]))
        i += 3 + length
    return frames


NOTICE_CONFIG = {**CONFIG, "ai_notice_text": "Hello, you're through to the AI assistant at Acme. This call is transcribed."}


async def test_the_recording_opens_the_call(tmp_path):
    key = ai_notice.key(NOTICE_CONFIG["ai_notice_text"], "Aoede", "m")
    _pcm_file(tmp_path, key, b"\x00\x20" * 4800)
    bridges = []

    def factory(config):
        bridges.append((config, FakeBridge()))
        return bridges[-1][1]

    backend = Backend({**NOTICE_CONFIG, "ai_notice_key": key})
    service = TelephonyService(backend, factory, FakeTransferer(), no_summary, timing=FAST, notice_dir=tmp_path)
    frames = await _one_call(service)
    (config, _), = bridges
    assert config["notice_played"] is True
    assert sum(1 for kind, p in frames if kind == KIND_AUDIO and any(p)) >= 9  # 0.2 s = 10 frames of 20 ms
    ((_, payload),) = backend.ingested
    assert payload["transcripts"][0] == {"speaker": "ai", "text": NOTICE_CONFIG["ai_notice_text"], "timestamp_ms": 0}


async def test_missing_recording_falls_back_and_warns(tmp_path, caplog):
    bridges = []

    def factory(config):
        bridges.append((config, FakeBridge()))
        return bridges[-1][1]

    key = ai_notice.key(NOTICE_CONFIG["ai_notice_text"], "Aoede", "m")  # never recorded
    backend = Backend({**NOTICE_CONFIG, "ai_notice_key": key})
    service = TelephonyService(backend, factory, FakeTransferer(), no_summary, timing=FAST, notice_dir=tmp_path)
    with caplog.at_level(logging.WARNING, logger="telephony.service"):
        await _one_call(service)
    (config, _), = bridges
    assert config["notice_played"] is False
    assert "AI notice recording isn't available" in caplog.text
    ((_, payload),) = backend.ingested
    assert payload["transcripts"] == []  # the AI says it itself, so its own words are transcribed

    # The live model is then told to say it first, word for word.
    from telephony.server import build_service

    told = build_service().bridge_factory({**config}).system_instruction
    assert "Your first words must be exactly the notice" in told and NOTICE_CONFIG["ai_notice_text"] in told
    played = build_service().bridge_factory({**config, "notice_played": True}).system_instruction
    assert "just heard a recorded notice" in played and NOTICE_CONFIG["ai_notice_text"] not in played


def test_possessive_is_filled_in_one_pass_so_a_braced_name_stays_plain_text():
    saved = "{organisation}'s AI assistant, {receptionist_name} speaking. This call is recorded."
    assert ai_notice.fill(saved, "Acme {receptionist_name}", "Sarah") == (
        "Acme {receptionist_name}'s AI assistant, Sarah speaking. This call is recorded.")
    assert ai_notice.fill("{organisation}'s AI. Recorded.", "{organisation}", None) == "{organisation}'s AI. Recorded."


def test_uppercase_possessive_s_in_a_saved_wording():
    saved = "{organisation}'S AI assistant. This call is recorded."
    assert ai_notice.fill(saved, "Harbourline Logistics", None).startswith("Harbourline Logistics' AI assistant")
    assert ai_notice.fill(saved, "Acme", None).startswith("Acme's AI assistant")


def test_receptionist_name_takes_the_possessive_rule_too():
    saved = "You're through to {receptionist_name}'s desk, an AI service. Calls are recorded."
    assert ai_notice.fill(saved, "Acme", "James").startswith("You're through to James' desk")
    assert ai_notice.fill(saved, "Acme", "Sarah").startswith("You're through to Sarah's desk")
    assert ai_notice.fill(saved, "Acme", "Lloyd's").startswith("You're through to Lloyd's desk")


@pytest.mark.parametrize("apostrophe", ["‘", "ʼ", "´", "`"])
def test_lookalike_apostrophes_in_a_saved_wording_take_the_rule(apostrophe):
    org_saved = "{organisation}" + apostrophe + "s AI assistant. This call is recorded."
    assert ai_notice.fill(org_saved, "Harbourline Logistics", None).startswith("Harbourline Logistics' AI assistant")
    name_saved = "{receptionist_name}" + apostrophe + "s AI desk. This call is recorded."
    assert ai_notice.fill(name_saved, "Acme", "James").startswith("James' AI desk")


def test_an_organisation_already_ending_in_apostrophe_s_is_not_given_another():
    saved = "{organisation}'s AI assistant. This call is recorded."
    assert ai_notice.fill(saved, "Lloyd's", None).startswith("Lloyd's AI assistant")


# ------------------------------------------------------------------ the meeting notice (#57)


def test_the_meeting_notice_is_recorded_with_the_exact_text(db, tenant, synth):
    assert ai_notice.meeting_notice_text() == "Keeva, an AI assistant, is taking notes on this call."
    key = ai_notice.meeting_notice_key("Aoede", "m")
    assert key == ai_notice.key("Keeva, an AI assistant, is taking notes on this call.", "Aoede", "m")
    # Kept and recorded for an organisation with meetings on; one without them has no use for it.
    assert key not in [n.key for n in ai_notice.wanted(db)]
    tenant.meetings_enabled = True
    db.commit()
    wanted = [n for n in ai_notice.wanted(db) if n.text == ai_notice.meeting_notice_text()]
    assert [(n.voice, n.model) for n in wanted] == [(tenant.ai_voice or "Aoede", live_model())]
    asyncio.run(ai_notice.ensure_all(wanted))
    assert synth == [(ai_notice.meeting_notice_text(), wanted[0].voice, wanted[0].model)]
    assert ai_notice.audio_ready(wanted[0].key)


def test_the_telephony_config_carries_the_meeting_notice_key(client, db, tenant):
    body = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert body["meeting_notice_key"] is None  # meetings are off
    tenant.meetings_enabled = True
    db.commit()
    body = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert body["meeting_notice_key"] == ai_notice.meeting_notice_key(tenant.ai_voice or "Aoede", live_model())
