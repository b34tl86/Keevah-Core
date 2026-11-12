"""Waiting audio on the transfers Asterisk handles (issue #30): each organisation's (and department's) waiting audio
written as an Asterisk music on hold class, with its messages mixed in, and the class sent with each call."""
import hashlib

import numpy as np
import pytest

from backend.config import settings
from backend.models import WaitingAudioFile
from backend.services import ai_models, ai_notice, asterisk_config, transfer_audio, waiting_audio
from telephony.audio import ASTERISK_RATE, hold_tone_pcm
from telephony.hold_music import track_pcm
from telephony.waiting import transfer_class
from tests.test_asterisk_config import _wire

H = {"X-CSRF-Token": "test-csrf-token"}
SECOND = 2 * ASTERISK_RATE  # bytes of 8 kHz 16-bit audio


@pytest.fixture
def asterisk_dir(tmp_path, monkeypatch):
    folder = tmp_path / "asterisk"
    folder.mkdir()
    monkeypatch.setattr(settings, "asterisk_config_dir", str(folder))
    return folder


def tone(seconds: float, freq: float = 440.0, level: float = 0.3) -> bytes:
    t = np.arange(int(seconds * ASTERISK_RATE)) / ASTERISK_RATE
    return np.rint(level * 32767 * np.sin(2 * np.pi * freq * t)).astype("<i2").tobytes()


def stored(db, tenant, pcm: bytes, kind: str = "music") -> WaitingAudioFile:
    key = hashlib.sha256(pcm).hexdigest()
    waiting_audio.save(tenant.id, waiting_audio.Converted(pcm, key))
    found = WaitingAudioFile(tenant_id=tenant.id, kind=kind, name=f"{kind}.wav", key=key,
                             duration_ms=len(pcm) * 1000 // SECOND, rights_confirmed=True)
    db.add(found)
    db.commit()
    return found


def choose(db, tenant, setting) -> None:
    tenant.waiting_audio = waiting_audio.normalise(setting)
    db.commit()


def audio(folder, name):
    return (folder / "moh" / name / "wait.sln").read_bytes()


# ------------------------------------------------------------------ class names


def test_class_names_are_safe_for_asterisk():
    assert transfer_audio.class_name(3) == "keevah-3"
    sales = transfer_audio.class_name(3, "Sales & Lettings")
    assert sales.startswith("keevah-3-sales-lettings-") and transfer_audio.CLASS.fullmatch(sales)
    # Names that slug the same stay apart; a name with no letters still gets a class.
    assert transfer_audio.class_name(3, "Sales!") != transfer_audio.class_name(3, "sales")
    assert transfer_audio.CLASS.fullmatch(transfer_audio.class_name(3, "مبيعات"))
    assert transfer_audio.CLASS.fullmatch(transfer_audio.class_name(3, "x" * 200))


def test_each_kind_of_waiting_audio_has_a_class_and_silence_rings(db, tenant):
    assert transfer_audio.classes(tenant) == {"default": "keevah-%d" % tenant.id, "departments": {}}  # hold tone
    choose(db, tenant, {"default": {"source": "silence"},
                        "departments": {"billing": {"source": "music", "track": "ambient"},
                                        "support": {"source": "silence"}}})
    names = transfer_audio.classes(tenant)
    assert names["default"] == transfer_audio.RING and names["departments"]["support"] == transfer_audio.RING
    assert names["departments"]["billing"] == transfer_audio.class_name(tenant.id, "billing")
    # Silence with messages: the messages still play, between silence.
    choose(db, tenant, {"default": {"source": "silence", "messages": [{"text": "Thanks for waiting."}]},
                        "departments": {"support": {"source": "silence", "messages": False}}})
    names = transfer_audio.classes(tenant)
    assert names["default"] == f"keevah-{tenant.id}" and names["departments"]["support"] == transfer_audio.RING


def test_each_call_is_sent_its_classes_only_when_keevah_writes_asterisks_configuration(db, tenant, asterisk_dir,
                                                                                         monkeypatch):
    choose(db, tenant, {"default": {"source": "music", "track": "calm-piano"},
                        "departments": {"support": {"source": "silence", "messages": False}}})
    config = waiting_audio.telephony_config(db, tenant, "model")
    sent = transfer_audio.with_classes(tenant, config)
    assert sent["default"]["moh"] == f"keevah-{tenant.id}" and sent["departments"]["support"]["moh"] == ""
    call = {"waiting_audio": sent}
    assert transfer_class(call) == f"keevah-{tenant.id}"
    assert transfer_class(call, "support") == "" and transfer_class(call, "billing") == f"keevah-{tenant.id}"
    monkeypatch.setattr(settings, "asterisk_config_dir", "")
    assert transfer_audio.with_classes(tenant, config) == config
    assert transfer_class({"waiting_audio": config}) is None


@pytest.mark.parametrize("moh", ["default", "keevah-1\nmode=custom", 3, None])
def test_the_telephony_service_never_sets_a_class_that_isnt_keevahs(moh):
    assert transfer_class({"waiting_audio": {"default": {"moh": moh}}}) is None


# ------------------------------------------------------------------ the audio


def test_the_hold_tone_is_written_as_the_file():
    pcm, fell_back = transfer_audio.render({"source": "tone", "messages": []}, 1)
    cycle = hold_tone_pcm()
    assert not fell_back and len(pcm) >= transfer_audio.MIN_LOOP_SECONDS * SECOND and len(pcm) % len(cycle) == 0
    assert pcm[:len(cycle)] == cycle


def test_built_in_music_is_written_as_the_file():
    pcm, _ = transfer_audio.render({"source": "music", "track": "soft-acoustic", "messages": []}, 1)
    track = track_pcm("soft-acoustic")
    assert pcm.startswith(track) and len(pcm) % len(track) == 0


def test_an_upload_is_written_as_the_file(db, tenant):
    music = stored(db, tenant, tone(70.0))
    pcm, fell_back = transfer_audio.render({"source": "custom", "file": music.key, "messages": []}, tenant.id)
    assert pcm == waiting_audio.read_audio(tenant.id, music.key) and not fell_back


def test_an_upload_that_cant_be_read_falls_back_to_the_hold_tone(db, tenant):
    pcm, fell_back = transfer_audio.render({"source": "custom", "file": "f" * 64, "messages": []}, tenant.id)
    assert fell_back and pcm.startswith(hold_tone_pcm())


def test_messages_are_mixed_in_at_the_set_interval(db, tenant):
    music, message = tone(5.0, 300.0), tone(2.0, 800.0, level=0.5)
    found = stored(db, tenant, message, "message")
    music_file = stored(db, tenant, music)
    choice = {"source": "custom", "file": music_file.key, "messages": [{"upload": found.key}, {"upload": found.key}],
              "every": 15}
    pcm, _ = transfer_audio.render(choice, tenant.id)
    gap = 15 * SECOND
    assert len(pcm) == 2 * (gap + len(message))
    assert pcm[gap:gap + len(message)] == message and pcm[2 * gap + len(message):] == message
    # The music fades out before the message and back in after it: no click either side.
    first = np.frombuffer(pcm[:gap], "<i2")
    assert abs(int(first[0])) < 50 and abs(int(first[-1])) < 50
    assert np.abs(first[gap // 4:gap // 2]).max() > 5000  # the music itself, in between
    # Where the music had got to carries on after the message (15 s into a 5 s loop: the start again).
    second = np.frombuffer(pcm[gap + len(message):2 * gap + len(message)], "<i2")
    assert np.array_equal(second[SECOND:2 * SECOND], np.frombuffer(music, "<i2")[SECOND:2 * SECOND])


def test_a_spoken_message_is_mixed_in(db, tenant):
    choose(db, tenant, {"default": {"source": "silence", "messages": [{"text": "Thanks for waiting."}],
                                    "message_every": 20}})
    key = ai_notice.key("Thanks for waiting.", tenant.ai_voice or ai_notice.DEFAULT_VOICE,
                        ai_models.get_models(db).live_model)
    ai_notice.path(key).parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(24000) / 24000
    ai_notice.path(key).write_bytes(np.rint(9000 * np.sin(2 * np.pi * 500 * t)).astype("<i2").tobytes())
    choice = waiting_audio.telephony_config(db, tenant, ai_models.get_models(db).live_model)["default"]
    pcm, _ = transfer_audio.render(choice, tenant.id)
    gap = 20 * SECOND
    assert not any(pcm[:gap]) and np.abs(np.frombuffer(pcm[gap:], "<i2")).max() > 5000  # silence, then the message


def test_a_message_not_recorded_yet_is_left_out(db, tenant):
    choose(db, tenant, {"default": {"source": "music", "track": "ambient",
                                    "messages": [{"text": "Not recorded yet."}]}})
    choice = waiting_audio.telephony_config(db, tenant, ai_models.get_models(db).live_model)["default"]
    pcm, _ = transfer_audio.render(choice, tenant.id)
    assert pcm.startswith(track_pcm("ambient"))


# ------------------------------------------------------------------ written for Asterisk


def test_sync_writes_a_class_and_file_per_organisation_and_department(db, tenant, asterisk_dir):
    _wire(db, tenant)
    choose(db, tenant, {"default": {"source": "music", "track": "calm-piano"},
                        "departments": {"billing": {"source": "tone"}, "support": {"source": "silence",
                                                                                 "messages": False}}})
    assert asterisk_config.sync(db) is None
    conf = (asterisk_dir / "musiconhold.conf").read_text()
    billing = transfer_audio.class_name(tenant.id, "billing")
    for name in (f"keevah-{tenant.id}", billing):
        assert f"[{name}]\nmode=files\ndirectory={asterisk_dir / 'moh' / name}\n" in conf
    assert conf.count("[keevah-") == 2  # support is silence: ringing, no class
    assert audio(asterisk_dir, f"keevah-{tenant.id}").startswith(track_pcm("calm-piano"))
    assert audio(asterisk_dir, billing).startswith(hold_tone_pcm())
    assert oct((asterisk_dir / "moh" / billing / "wait.sln").stat().st_mode & 0o777) in ("0o640", "0o666")
    # The route sets the organisation's class for the fallback Dial(), and asks for a reload.
    assert f" same => n,Set(AI_MOH_CLASS=keevah-{tenant.id})\n" in (asterisk_dir / "extensions.conf").read_text()
    assert (asterisk_dir / "reload").is_file()


def test_unwired_organisations_get_no_class(db, tenant, asterisk_dir):
    asterisk_config.sync(db)
    assert "[keevah-" not in (asterisk_dir / "musiconhold.conf").read_text()


def test_silence_rings_from_the_route_too(db, tenant, asterisk_dir):
    _wire(db, tenant)
    choose(db, tenant, {"default": {"source": "silence"}})
    asterisk_config.sync(db)
    assert " same => n,Set(AI_MOH_CLASS=)\n" in (asterisk_dir / "extensions.conf").read_text()
    assert "[keevah-" not in (asterisk_dir / "musiconhold.conf").read_text()


def test_a_changed_setting_rewrites_the_files_and_only_a_new_class_needs_a_reload(db, tenant, asterisk_dir):
    _wire(db, tenant)
    asterisk_config.sync(db)
    (asterisk_dir / "reload").unlink()
    choose(db, tenant, {"default": {"source": "music", "track": "ambient"}})
    asterisk_config.sync(db)
    assert audio(asterisk_dir, f"keevah-{tenant.id}").startswith(track_pcm("ambient"))
    assert not (asterisk_dir / "reload").exists()  # the same class: Asterisk opens the file afresh for each caller
    choose(db, tenant, {"default": {"source": "music", "track": "ambient"},
                        "departments": {"billing": {"source": "tone"}}})
    asterisk_config.sync(db)
    assert (asterisk_dir / "reload").is_file()
    # A department that no longer has its own: its class and folder go.
    choose(db, tenant, {"default": {"source": "music", "track": "ambient"}})
    asterisk_config.sync(db)
    assert not (asterisk_dir / "moh" / transfer_audio.class_name(tenant.id, "billing")).exists()
    assert transfer_audio.class_name(tenant.id, "billing") not in (asterisk_dir / "musiconhold.conf").read_text()


def test_saving_the_waiting_audio_rewrites_the_file(admin_client, db, tenant, asterisk_dir):
    _wire(db, tenant)
    asterisk_config.sync(db)
    assert audio(asterisk_dir, f"keevah-{tenant.id}").startswith(hold_tone_pcm())
    response = admin_client.put(f"/api/tenants/{tenant.id}", headers=H,
                                json={"waiting_audio": {"default": {"source": "music", "track": "light-corporate"}}})
    assert response.status_code == 200, response.text
    assert audio(asterisk_dir, f"keevah-{tenant.id}").startswith(track_pcm("light-corporate"))


def test_audio_that_cant_be_made_falls_back_to_the_hold_tone(db, tenant, asterisk_dir, monkeypatch):
    _wire(db, tenant)
    choose(db, tenant, {"default": {"source": "music", "track": "calm-piano"}})

    def broken(choice, tenant_id):
        raise RuntimeError("boom")

    monkeypatch.setattr(transfer_audio, "render", broken)
    assert asterisk_config.sync(db) is None
    assert audio(asterisk_dir, f"keevah-{tenant.id}").startswith(hold_tone_pcm())


def test_a_folder_that_cant_be_written_is_said_and_shown_in_system_health(db, tenant, asterisk_dir):
    from backend.services import system_status

    _wire(db, tenant)
    (asterisk_dir / "moh").write_text("not a folder")
    assert "waiting audio for transfers" in asterisk_config.sync(db)
    assert "[from-test]" in (asterisk_dir / "extensions.conf").read_text()  # the routes are still written
    check = system_status.check_waiting_audio(db)
    assert check.status == "warning" and "Test Corp" in check.detail and "transfers" in check.detail


def test_system_health_is_ok_once_written(db, tenant, asterisk_dir):
    from backend.services import system_status

    _wire(db, tenant)
    asterisk_config.sync(db)
    assert system_status.check_waiting_audio(db).status == "ok"


async def test_typed_messages_are_written_in_once_recorded(db, tenant, asterisk_dir, monkeypatch):
    _wire(db, tenant)
    choose(db, tenant, {"default": {"source": "music", "track": "ambient", "messages": [{"text": "Hello there."}],
                                    "message_every": 15}})
    asterisk_config.sync(db)
    before = audio(asterisk_dir, f"keevah-{tenant.id}")
    model = ai_models.get_models(db).live_model
    notices = waiting_audio.spoken(tenant, model)

    async def recorded(found):
        for n in found:
            ai_notice.path(n.key).parent.mkdir(parents=True, exist_ok=True)
            ai_notice.path(n.key).write_bytes(bytes(48000))

    monkeypatch.setattr(waiting_audio, "record", recorded)
    await transfer_audio.record_then_write(notices, db.get_bind())
    after = audio(asterisk_dir, f"keevah-{tenant.id}")
    assert after != before and len(after) > 15 * SECOND
