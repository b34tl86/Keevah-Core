"""Waiting audio (issue #27): uploads converted for phone lines, the setting saved with the organisation's others,
what the telephony service is sent, typed messages recorded in the receptionist's voice, the test call, System health,
backups and the audit log."""
import io
import json
import secrets
import tarfile
import wave

import numpy as np
import pytest
from sqlalchemy import select

from backend.models import AuditEvent, TestCall, WaitingAudioFile
from backend.services import ai_models, ai_notice, test_calls, waiting_audio
from backend.services.backup import archive
from backend.services.scope import resolve_scope
from telephony.hold_music import MESSAGE_RMS, MUSIC_PEAK, MUSIC_RMS
from tests.conftest import make_tenant
from tests.test_backup import make_install
from tests.test_test_calls import SECRET, UUID, wire

H = {"X-CSRF-Token": "test-csrf-token"}


def wav(seconds: float = 3.0, *, rate: int = 44100, channels: int = 2, width: int = 2, level: float = 0.5,
        silence: float = 0.5, freq: float = 440.0) -> bytes:
    """A WAV file: `silence` seconds of nothing either side of a tone."""
    t = np.arange(int(seconds * rate)) / rate
    tone = level * np.sin(2 * np.pi * freq * t)
    pad = np.zeros(int(silence * rate))
    mono = np.concatenate([pad, tone, pad])
    frames = np.repeat(mono[:, None], channels, axis=1).reshape(-1)
    if width == 1:
        data = np.clip(np.rint(frames * 127 + 128), 0, 255).astype(np.uint8).tobytes()
    elif width == 3:
        ints = np.clip(np.rint(frames * 8388607), -8388608, 8388607).astype("<i4")
        data = b"".join(int(v).to_bytes(4, "little", signed=True)[:3] for v in ints)
    else:
        data = np.clip(np.rint(frames * 32767), -32768, 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(data)
    return buf.getvalue()


def level(pcm: bytes) -> float:
    s = np.frombuffer(pcm, "<i2").astype(np.float64) / 32768
    return float(np.sqrt(np.mean(s ** 2)))


def route(tenant, rest: str = "") -> str:
    return f"/api/tenants/{tenant.id}/waiting-audio{rest}"


def upload(client, tenant, data: bytes, *, name="hold.wav", kind="music", rights=True):
    return client.post(route(tenant, "/files"), headers=H, files={"file": (name, data, "audio/wav")},
                       data={"kind": kind, "rights_confirmed": "true" if rights else "false"})


def save(client, tenant, setting):
    return client.put(f"/api/tenants/{tenant.id}", headers=H, json={"waiting_audio": setting})


def events(db, action):
    return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action)))


# ------------------------------------------------------------------ converting


def test_a_wav_is_made_phone_ready():
    converted = waiting_audio.convert(wav(3.0, silence=0.7), "music")
    seconds = converted.duration_ms / 1000
    assert 2.4 <= seconds <= 3.2  # the silence either end trimmed (and half a second crossfaded into the loop)
    assert len(converted.pcm) % 2 == 0 and abs(level(converted.pcm) - MUSIC_RMS) < 0.006
    assert np.abs(np.frombuffer(converted.pcm, "<i2")).max() <= MUSIC_PEAK * 32768 + 1
    assert converted.key == __import__("hashlib").sha256(converted.pcm).hexdigest()


@pytest.mark.parametrize("width,rate,channels", [(1, 8000, 1), (3, 48000, 2), (2, 22050, 1), (2, 16000, 2)])
def test_wav_in_any_plain_pcm_form(width, rate, channels):
    converted = waiting_audio.convert(wav(1.5, rate=rate, channels=channels, width=width), "message")
    assert 1.4 <= converted.duration_ms / 1000 <= 1.7
    assert abs(level(converted.pcm) - MESSAGE_RMS) < 0.02


@pytest.mark.parametrize("data,message", [
    (b"just some text, called hold.mp3", waiting_audio.NOT_AUDIO),
    (b"\x7fELF\x02\x01\x01" + bytes(100), waiting_audio.NOT_AUDIO),
])
def test_content_decides_not_the_name(data, message):
    with pytest.raises(waiting_audio.UploadProblem, match=message):
        waiting_audio.convert(data, "music")


def test_silence_too_long_and_too_big():
    with pytest.raises(waiting_audio.UploadProblem, match="silent"):
        waiting_audio.convert(wav(2.0, level=0.0), "music")
    with pytest.raises(waiting_audio.UploadProblem, match="a minute"):
        waiting_audio.convert(wav(61, rate=8000, channels=1, silence=0), "message")
    with pytest.raises(waiting_audio.UploadProblem, match="10 minutes"):
        waiting_audio.convert(wav(602, rate=8000, channels=1, silence=0, level=0.1), "music")
    with pytest.raises(waiting_audio.UploadProblem, match="20 MB"):
        waiting_audio.convert(b"RIFF" + bytes(waiting_audio.MAX_BYTES), "music")


def test_mp3_without_ffmpeg_says_what_to_do(monkeypatch):
    monkeypatch.setattr(waiting_audio.shutil, "which", lambda name: None)
    with pytest.raises(waiting_audio.UploadProblem) as problem:
        waiting_audio.convert(b"ID3\x04\x00" + bytes(200), "music")
    assert str(problem.value) == "This server can't convert MP3 files yet: install ffmpeg, or upload a WAV."
    assert waiting_audio.formats() == ["wav"]


def test_mp3_m4a_and_ogg_go_through_ffmpeg(monkeypatch):
    """ffmpeg itself is faked: it hands back 8 kHz mono PCM, which is then evened out like any upload."""
    seen = []
    pcm = (0.4 * np.sin(2 * np.pi * 300 * np.arange(16000) / 8000) * 32767).astype("<i2").tobytes()

    def fake_run(args, **kwargs):
        seen.append(args)
        return __import__("subprocess").CompletedProcess(args, 0, stdout=pcm, stderr=b"")

    monkeypatch.setattr(waiting_audio.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(waiting_audio.subprocess, "run", fake_run)
    for data in (b"ID3\x04" + bytes(100), b"\x00\x00\x00\x20ftypM4A " + bytes(100), b"OggS" + bytes(100)):
        assert waiting_audio.convert(data, "music").duration_ms > 1000
    assert all(a[0] == "/usr/bin/ffmpeg" and "-ar" in a and "8000" in a and "-ac" in a for a in seen)
    assert waiting_audio.formats() == ["mp3", "wav", "m4a", "ogg"]


# ------------------------------------------------------------------ uploads


def test_upload_play_and_delete(admin_client, db, tenant):
    resp = upload(admin_client, tenant, wav())
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "hold.wav" and body["kind"] == "music" and body["rights_confirmed"] is True
    found = db.get(WaitingAudioFile, body["id"])
    assert waiting_audio.audio_ready(tenant.id, found.key)
    (line,) = events(db, "waiting_audio.uploaded")
    assert line.details["rights_confirmed"] is True and line.details["name"] == "hold.wav"

    played = admin_client.get(route(tenant, f"/files/{found.id}/audio"))
    assert played.status_code == 200 and played.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(played.content)) as out:
        assert out.getframerate() == 8000 and out.getnchannels() == 1

    listed = admin_client.get(route(tenant)).json()
    assert [f["id"] for f in listed["files"]] == [found.id] and listed["files"][0]["in_use"] is False
    assert [t["name"] for t in listed["tracks"]] == ["Calm piano", "Soft acoustic", "Light corporate", "Ambient"]
    assert "wav" in listed["formats"]

    assert admin_client.delete(route(tenant, f"/files/{found.id}"), headers=H).status_code == 204
    assert not waiting_audio.audio_ready(tenant.id, found.key)
    assert events(db, "waiting_audio.deleted")


def test_upload_needs_the_rights_confirmation_and_real_audio(admin_client, db, tenant):
    resp = upload(admin_client, tenant, wav(), rights=False)
    assert resp.status_code == 422 and resp.json()["detail"] == waiting_audio.NEEDS_RIGHTS
    resp = upload(admin_client, tenant, b"<html>not audio</html>", name="tune.mp3")
    assert resp.status_code == 422 and resp.json()["detail"] == waiting_audio.NOT_AUDIO
    assert db.scalar(select(WaitingAudioFile.id)) is None


def test_an_upload_in_use_cant_be_deleted(admin_client, db, tenant):
    file_id = upload(admin_client, tenant, wav()).json()["id"]
    assert save(admin_client, tenant, {"default": {"source": "custom", "file_id": file_id}}).status_code == 200
    resp = admin_client.delete(route(tenant, f"/files/{file_id}"), headers=H)
    assert resp.status_code == 409 and resp.json()["detail"] == waiting_audio.IN_USE
    assert admin_client.get(route(tenant)).json()["files"][0]["in_use"] is True
    assert save(admin_client, tenant, {"default": {"source": "music", "track": "ambient"}}).status_code == 200
    assert admin_client.delete(route(tenant, f"/files/{file_id}"), headers=H).status_code == 204


def test_never_another_organisations_upload(admin_client, db, tenant):
    other = make_tenant(db, "Globex", "globex")
    theirs = WaitingAudioFile(tenant_id=other.id, kind="music", name="x.wav", key="cd" * 32, duration_ms=1000,
                              rights_confirmed=True)
    db.add(theirs)
    db.commit()
    assert admin_client.get(route(tenant, f"/files/{theirs.id}/audio")).status_code == 404
    assert admin_client.delete(route(tenant, f"/files/{theirs.id}"), headers=H).status_code == 404
    resp = save(admin_client, tenant, {"default": {"source": "custom", "file_id": theirs.id}})
    assert resp.status_code == 422 and resp.json()["detail"] == waiting_audio.GONE


def test_built_in_tracks_and_the_tone_preview(admin_client, tenant):
    for track in ("calm-piano", "tone"):
        resp = admin_client.get(route(tenant, f"/tracks/{track}/audio"))
        assert resp.status_code == 200 and resp.content[:4] == b"RIFF"
    assert admin_client.get(route(tenant, "/tracks/nope/audio")).status_code == 404


# ------------------------------------------------------------------ the setting


def test_choosing_music_with_messages_and_department_overrides(admin_client, db, tenant):
    message_id = upload(admin_client, tenant, wav(2.0), kind="message").json()["id"]
    setting = {
        "default": {"source": "music", "track": "calm-piano", "message_every": 30,
                    "messages": [{"text": "Thanks for waiting, we'll be with you shortly."}, {"file_id": message_id}]},
        "departments": {"billing": {"source": "silence", "messages": False},
                        "support": {"source": "music", "track": "ambient"}},
    }
    resp = save(admin_client, tenant, setting)
    assert resp.status_code == 200, resp.text
    saved = resp.json()["waiting_audio"]
    assert saved["default"]["track"] == "calm-piano" and saved["default"]["file_id"] is None
    assert saved["departments"]["billing"] == {"source": "silence", "track": None, "file_id": None, "messages": False}
    (line,) = events(db, "tenant.waiting_audio_changed")
    assert line.details["before"]["default"] == "tone"
    assert line.details["after"] == {"default": "music:calm-piano", "messages": 2, "message_every": 30,
                                     "departments": {"billing": "silence", "support": "music:ambient"}}
    assert not events(db, "tenant.updated")  # said once, in its own line

    # Saving the same again changes nothing and says nothing.
    assert save(admin_client, tenant, setting).status_code == 200
    assert len(events(db, "tenant.waiting_audio_changed")) == 1

    # Back to the hold tone: stored as nothing.
    assert save(admin_client, tenant, None).json()["waiting_audio"] is None


@pytest.mark.parametrize("setting,detail", [
    ({"default": {"source": "music"}}, "Choose a built-in track."),
    ({"default": {"source": "music", "track": "polka"}}, "Choose a built-in track."),
    ({"default": {"source": "custom"}}, "Choose an upload, or upload a file first."),
    ({"default": {"messages": [{"text": "Hi", "file_id": 1}]}}, "Type a message or choose a recording, not both."),
    ({"default": {"message_every": 5}}, None),
    ({"default": {"messages": [{"text": "x"}] * 6}}, None),
])
def test_settings_that_cant_be_saved(admin_client, tenant, setting, detail):
    resp = save(admin_client, tenant, setting)
    assert resp.status_code == 422
    if detail:
        assert detail in resp.text


def test_a_department_must_exist_and_follows_a_rename(admin_client, db, tenant):
    resp = save(admin_client, tenant, {"departments": {"sales": {"source": "silence"}}})
    assert resp.status_code == 422 and resp.json()["detail"] == "There's no department called sales."
    assert save(admin_client, tenant, {"departments": {"billing": {"source": "silence"}}}).status_code == 200
    resp = admin_client.put(f"/api/tenants/{tenant.id}", headers=H,
                            json={"department_extensions": {"accounts": "1001", "support": "1002"}})
    assert resp.status_code == 200
    assert resp.json()["waiting_audio"] is None  # billing's own waiting audio went with it


def test_a_manager_cant_change_it_but_can_save_departments(manager_client, admin_client, tenant):
    assert save(admin_client, tenant, {"default": {"source": "music", "track": "ambient"}}).status_code == 200
    assert save(manager_client, tenant, {"default": {"source": "silence"}}).status_code == 403
    current = admin_client.get(f"/api/tenants/{tenant.id}").json()["waiting_audio"]
    resp = manager_client.put(f"/api/tenants/{tenant.id}", headers=H,
                              json={"waiting_audio": current, "department_extensions": {"billing": "1009",
                                                                                         "support": "1002"}})
    assert resp.status_code == 200  # sent as it is: no change, no capability needed
    assert manager_client.get(route(tenant)).status_code == 200  # seeing the uploads: settings.view
    assert upload(manager_client, tenant, wav()).status_code == 403


def test_typed_messages_are_recorded_in_the_receptionists_voice(admin_client, db, tenant, monkeypatch):
    said = []

    async def fake(text, voice, model):
        said.append((text, voice))
        return b"\x10\x00" * 4800

    monkeypatch.setattr(ai_notice, "_synthesize", fake)
    tenant.ai_voice = "Kore"
    db.commit()
    text = "Thanks for waiting."
    assert save(admin_client, tenant, {"default": {"messages": [{"text": text}]}}).status_code == 200
    assert (text, "Kore") in said
    db.refresh(tenant)
    model = ai_models.get_models(db).live_model
    (notice,) = waiting_audio.spoken(tenant, model)
    assert ai_notice.audio_ready(notice.key)
    assert admin_client.get(route(tenant)).json()["unrecorded"] == []

    # A new voice is a new recording.
    resp = admin_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"ai_voice": "Puck"})
    assert resp.status_code == 200 and (text, "Puck") in said

    preview = admin_client.post(route(tenant, "/message-preview"), headers=H, json={"text": "Draft wording"})
    assert preview.status_code == 200 and preview.content[:4] == b"RIFF"


def test_what_the_telephony_service_is_sent(admin_client, client, db, tenant):
    music_id = upload(admin_client, tenant, wav()).json()["id"]
    message_id = upload(admin_client, tenant, wav(2.0), kind="message").json()["id"]
    save(admin_client, tenant, {
        "default": {"source": "custom", "file_id": music_id, "message_every": 40,
                    "messages": [{"text": "Thanks for waiting."}, {"file_id": message_id}]},
        "departments": {"billing": {"source": "music", "track": "ambient", "messages": False}}})
    config = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()["waiting_audio"]
    keys = {f.id: f.key for f in db.scalars(select(WaitingAudioFile))}
    model = ai_models.get_models(db).live_model
    spoken = ai_notice.key("Thanks for waiting.", tenant.ai_voice or "Aoede", model)
    assert config["default"] == {"source": "custom", "track": None, "file": keys[music_id], "every": 40,
                                 "messages": [{"spoken": spoken}, {"upload": keys[message_id]}]}
    assert config["departments"]["billing"] == {"source": "music", "track": "ambient", "file": None, "every": 40,
                                                "messages": []}
    plain = make_tenant(db, "Plain", "plain")
    assert client.get(f"/internal/config/{plain.id}", headers=SECRET).json()["waiting_audio"] == {
        "default": {"source": "tone", "track": None, "file": None, "messages": [], "every": 45}, "departments": {}}


# ------------------------------------------------------------------ the test call


def test_a_test_call_plays_the_waiting_audio(admin_client, manager_client, client, db, tenant, monkeypatch):
    ran = []

    async def fake_run(test_id, engine):
        ran.append(test_id)

    monkeypatch.setattr(test_calls, "run", fake_run)
    assert admin_client.post(route(tenant, "/test-call"), headers=H, json={"target": "201"}).status_code == 422
    wire(db, tenant)
    resp = admin_client.post(route(tenant, "/test-call"), headers=H, json={"target": "201", "department": "billing"})
    assert resp.status_code == 202, resp.text
    test = db.get(TestCall, resp.json()["id"])
    assert (test.purpose, test.department) == ("waiting_audio", "billing") and ran == [test.id]
    assert manager_client.post(route(tenant, "/test-call"), headers=H, json={"target": "201"}).status_code == 403
    bad = admin_client.post(route(tenant, "/test-call"), headers=H, json={"target": "202", "department": "sales"})
    assert bad.status_code == 422

    token = secrets.token_urlsafe(32)
    test.status, test.token_hash = "ringing", test_calls.token_digest(token)
    db.commit()
    claim = client.post("/internal/test-calls/claim", headers=SECRET,
                        json={"token": token, "tenant_id": tenant.id, "call_uuid": UUID}).json()
    assert claim == {"ok": True, "reason": None, "waiting_test": {"department": "billing", "seconds": 45}}
    assert client.post("/internal/test-calls/finished", headers=SECRET,
                       json={"tenant_id": tenant.id, "call_uuid": UUID}).status_code == 204
    db.expire_all()
    assert db.get(TestCall, test.id).status == "finished"
    shown = admin_client.get(route(tenant, f"/test-call/{test.id}")).json()
    assert shown["status"] == "finished"
    assert test.id not in [t["id"] for t in admin_client.get(f"/api/tenants/{tenant.id}/test-calls").json()]
    (requested,) = events(db, "test_call.requested")
    assert requested.details == {"target": "201", "plays": "waiting_audio"}


def test_a_test_call_lasts_until_the_first_message(db, tenant):
    tenant.waiting_audio = waiting_audio.normalise({"default": {"messages": [{"text": "Hi"}], "message_every": 60}})
    assert waiting_audio.test_seconds(tenant, None) == 80
    tenant.waiting_audio = None
    assert waiting_audio.test_seconds(tenant, None) == 45


# ------------------------------------------------------------------ System health, backups, removal


def test_system_health_says_when_an_upload_cant_play(admin_client, super_admin_client, db, tenant):
    from backend.services import system_status

    assert system_status.check_waiting_audio(db).status == "ok"
    file_id = upload(admin_client, tenant, wav()).json()["id"]
    save(admin_client, tenant, {"default": {"source": "custom", "file_id": file_id}})
    db.expire_all()  # the routes saved it in sessions of their own
    assert system_status.check_waiting_audio(db).status == "ok"
    waiting_audio.audio_path(tenant.id, db.get(WaitingAudioFile, file_id).key).unlink()
    check = system_status.check_waiting_audio(db)
    assert check.status == "warning" and "Test Corp" in check.detail and "hold tone" in check.detail
    checks = super_admin_client.get("/api/system/status").json()["checks"]
    assert any(c["name"] == "waiting_audio" and c["status"] == "warning" for c in checks)


def test_backups_include_the_waiting_audio(tmp_path):
    root = tmp_path / "live"
    root.mkdir()
    sources = make_install(root)
    folder = root / "data" / "waiting-audio"
    (folder / "1").mkdir(parents=True)
    (folder / "1" / f"{'ab' * 32}.pcm").write_bytes(b"\x01\x00" * 800)
    (folder / "2").mkdir(parents=True)
    (folder / "2" / f"{'cd' * 32}.pcm").write_bytes(b"\x02\x00" * 800)
    sources = archive.Sources(root=root, database=sources.database, env_file=sources.env_file,
                              knowledge=sources.knowledge, failed_ingest=sources.failed_ingest, waiting_audio=folder)
    staging = tmp_path / "staging"
    staging.mkdir()
    plain = archive.build(staging, sources=sources)
    with tarfile.open(plain) as tar:
        names = tar.getnames()
        manifest = json.loads(tar.extractfile("manifest.json").read())
    assert f"waiting_audio/1/{'ab' * 32}.pcm" in names and f"waiting_audio/2/{'cd' * 32}.pcm" in names
    assert manifest["paths"]["waiting_audio"] == "data/waiting-audio"
    checked = tmp_path / "checked"
    archive.read_verified(plain, checked)  # a restore accepts it
    assert (checked / "waiting_audio" / "1" / f"{'ab' * 32}.pcm").read_bytes() == b"\x01\x00" * 800


def test_an_organisations_backup_has_its_own_waiting_audio_only(tmp_path):
    import sqlite3

    root = tmp_path / "live"
    root.mkdir()
    sources = make_install(root)
    con = sqlite3.connect(sources.database)
    con.execute("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name TEXT)")
    con.execute("CREATE TABLE waiting_audio_files (id INTEGER PRIMARY KEY, tenant_id INTEGER, key TEXT)")
    con.execute("INSERT INTO tenants VALUES (1, 'Acme'), (2, 'Globex')")
    con.execute("INSERT INTO waiting_audio_files VALUES (1, 1, 'a'), (2, 2, 'b')")
    con.commit()
    con.close()
    folder = root / "data" / "waiting-audio"
    for tenant_id in (1, 2):
        (folder / str(tenant_id)).mkdir(parents=True)
        (folder / str(tenant_id) / f"{'ab' * 32}.pcm").write_bytes(b"\x01\x00" * 800)
    sources = archive.Sources(root=root, database=sources.database, env_file=sources.env_file,
                              knowledge=sources.knowledge, failed_ingest=sources.failed_ingest, waiting_audio=folder)
    staging = tmp_path / "staging"
    staging.mkdir()
    plain = archive.build_organisation(staging, archive.Organisation(1, "Acme", "acme"), sources=sources)
    with tarfile.open(plain) as tar:
        names = [n for n in tar.getnames() if n.startswith("waiting_audio/")]
        manifest = json.loads(tar.extractfile("manifest.json").read())
    assert names == [f"waiting_audio/1/{'ab' * 32}.pcm"]
    assert manifest["rows"]["waiting_audio_files"] == 1


def test_removing_an_organisation_removes_its_waiting_audio(admin_client, super_admin_client, db, tenant):
    upload(admin_client, tenant, wav())
    assert waiting_audio.folder(tenant.id).is_dir()
    tenant.is_active = False
    db.commit()
    resp = super_admin_client.post(f"/api/tenants/{tenant.id}/remove", headers=H, json={"confirm_name": tenant.name})
    assert resp.status_code == 204
    assert not waiting_audio.folder(tenant.id).exists()
    assert db.scalar(select(WaitingAudioFile.id)) is None


def test_the_organisations_scope_is_the_only_way_in(db, tenant, admin):
    scope = resolve_scope(db, admin, tenant.id)
    assert scope.tenant_id == tenant.id
    with pytest.raises(ValueError):
        waiting_audio.audio_path(tenant.id, "../../etc/passwd")
