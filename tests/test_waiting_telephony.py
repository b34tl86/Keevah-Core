"""Waiting audio on calls (issue #27): the built-in music, the player (loop, fades, messages), choosing it from the
call's settings with fallbacks, and the three places a caller waits (warm transfer, fallback and takeover)."""
import asyncio
import hashlib

import numpy as np
import pytest

from telephony import hold_music
from telephony.audio import FRAME_BYTES, hold_tone_pcm
from telephony.audiosocket import KIND_AUDIO, KIND_UUID, encode_frame
from telephony.consult import ACCEPTED
from telephony.hold_music import MUSIC_PEAK, MUSIC_RMS, RATE, TRACKS, track_pcm
from telephony.waiting import FADE_FRAMES, WaitingAudio, WaitingPlayer, load_upload
from tests.test_call_session import (FAST, FakeBridge, FakeTransferer, FakeWriter, assert_valid_ingest, build, hang_up,
                                     until, with_options)


def samples(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, "<i2").astype(np.float64) / 32768


def rms(pcm: bytes) -> float:
    s = samples(pcm)
    return float(np.sqrt(np.mean(s ** 2))) if len(s) else 0.0


# ------------------------------------------------------------------ the built-in music


@pytest.mark.parametrize("track", list(TRACKS))
def test_each_built_in_track_is_a_quiet_phone_ready_loop(track):
    pcm = track_pcm(track)
    s = samples(pcm)
    assert 15 * RATE <= len(s) <= 40 * RATE  # a loop of 15 to 40 seconds
    assert abs(rms(pcm) - MUSIC_RMS) < 0.004  # at the music level: about the hold tone's, well below speech
    assert np.abs(s).max() <= MUSIC_PEAK + 1e-3
    # Nothing the phone line can't carry: almost no energy above 3.5 kHz.
    spectrum = np.abs(np.fft.rfft(s)) ** 2
    freqs = np.fft.rfftfreq(len(s), 1 / RATE)
    assert spectrum[freqs > 3600].sum() / spectrum.sum() < 1e-4
    # Seamless: the jump from the last sample back to the first is no bigger than the music's own steps.
    steps = np.abs(np.diff(s))
    assert abs(s[0] - s[-1]) <= np.percentile(steps, 99.9)


def test_built_in_tracks_are_generated_the_same_every_time_and_differ_from_each_other():
    digests = {track: hashlib.sha256(track_pcm(track)).hexdigest() for track in TRACKS}
    assert len(set(digests.values())) == len(TRACKS) >= 4
    for track in TRACKS:
        assert hashlib.sha256(hold_music._RENDER[track]().tobytes()).digest()  # renders again without error
    assert hold_music._calm_piano().tobytes() == hold_music._calm_piano().tobytes()  # deterministic


def test_even_out_brings_quiet_and_loud_passages_together_and_limits_peaks():
    t = np.arange(4 * RATE) / RATE
    quiet_then_loud = np.sin(2 * np.pi * 440 * t) * np.where(t < 2, 0.02, 0.6)
    out = hold_music.even_out(quiet_then_loud, MUSIC_RMS, MUSIC_PEAK)
    first, second = out[: RATE], out[3 * RATE:]
    before = np.sqrt(np.mean(quiet_then_loud[3 * RATE:] ** 2)) / np.sqrt(np.mean(quiet_then_loud[:RATE] ** 2))
    after = np.sqrt(np.mean(second ** 2)) / np.sqrt(np.mean(first ** 2))
    assert after < before / 2.5  # 30 to 1 before; closer after (moved up to 6 dB each, so never flattened)
    assert np.abs(out).max() <= MUSIC_PEAK


def test_trim_and_seamless():
    t = np.arange(3 * RATE) / RATE
    tone = 0.3 * np.sin(2 * np.pi * 330 * t)
    padded = np.concatenate([np.zeros(RATE), tone, np.zeros(RATE)])
    trimmed = hold_music.trim_silence(padded)
    assert 3 * RATE <= len(trimmed) <= 3.2 * RATE
    loop = hold_music.seamless(np.random.default_rng(1).uniform(-0.1, 0.1, 2 * RATE))
    assert len(loop) == 2 * RATE - RATE // 2


# ------------------------------------------------------------------ the player


def music(frames: int = 20) -> bytes:
    """A loud steady test tone, `frames` 20 ms frames long."""
    return (np.full(frames * FRAME_BYTES // 2, 8000, "<i2")).tobytes()


def test_music_fades_in_loops_and_fades_out_without_a_click():
    player = WaitingPlayer(music(5))
    heard = [player.frame(True) for _ in range(30)]
    levels = [samples(f).max() for f in heard]
    assert levels[0] < levels[FADE_FRAMES - 2] < levels[FADE_FRAMES + 1]  # 200 ms fade in
    assert heard[FADE_FRAMES + 2] == heard[FADE_FRAMES + 7]  # then the loop, unchanged, round and round
    tail = []
    while (frame := player.frame(False)) is not None:
        tail.append(frame)
    assert len(tail) == FADE_FRAMES  # 200 ms fade out, then nothing
    assert samples(tail[-1]).max() < 0.03 and all(np.diff([samples(f).max() for f in tail]) < 0)
    assert player.frame(False) is None and not player.sounding


def test_nothing_fades_out_before_anything_played():
    player = WaitingPlayer(music(), fade_in=False)
    assert player.frame(False) is None and not player.sounding


def test_messages_play_in_turn_between_the_music():
    first, second = b"\x01\x02" * 800, b"\x03\x04" * 800  # 0.1 s each
    player = WaitingPlayer(music(), [first, second], every=0.2, fade_in=False)
    frames = [player.frame(True) for _ in range(120)]
    starts = [i for i, f in enumerate(frames) if f == first[:FRAME_BYTES]]
    others = [i for i, f in enumerate(frames) if f == second[:FRAME_BYTES]]
    assert starts and others and starts[0] < others[0]  # in turn: the first message, then the second
    assert len(starts) >= 2  # and round again


def test_silence_sends_nothing_but_still_plays_messages():
    message = b"\x05\x06" * 800
    player = WaitingPlayer(None, [message], every=0.1)
    frames = [player.frame(True) for _ in range(20)]
    assert frames[0] is None and message[:FRAME_BYTES] in frames
    assert WaitingPlayer(None).frame(True) is None


# ------------------------------------------------------------------ choosing it


def config(choice: dict | None, departments: dict | None = None) -> dict:
    return {"tenant_id": 7, "waiting_audio": {"default": choice, "departments": departments or {}}}


def test_the_settings_pick_the_music(tmp_path):
    waiting = WaitingAudio(tmp_path, tmp_path)
    assert waiting.player({}).name == "hold tone"  # nothing chosen
    chosen = waiting.player(config({"source": "music", "track": "ambient", "messages": [], "every": 45}))
    assert chosen.name == "Ambient"
    assert chosen.frame(True) != hold_tone_pcm()[:FRAME_BYTES]
    assert waiting.player(config({"source": "silence"})).frame(True) is None


def test_a_department_has_its_own(tmp_path):
    waiting = WaitingAudio(tmp_path, tmp_path)
    settings = config({"source": "music", "track": "ambient"}, {"sales": {"source": "music", "track": "calm-piano"}})
    assert waiting.player(settings, "sales").name == "Calm piano"
    assert waiting.player(settings, "support").name == "Ambient"
    assert waiting.player(settings, None).name == "Ambient"


def test_an_upload_plays_from_the_organisations_folder(tmp_path):
    key = "cd" * 32
    (tmp_path / "7").mkdir()
    (tmp_path / "7" / f"{key}.pcm").write_bytes(music(3))
    player = WaitingAudio(tmp_path, tmp_path).player(config({"source": "custom", "file": key}))
    assert player.name == "the organisation's upload"
    assert load_upload(tmp_path, 8, key) is None  # never another organisation's folder


@pytest.mark.parametrize("key", ["ef" * 32, "../../etc/passwd", None, "AB" * 32])
def test_an_upload_that_cant_play_is_the_hold_tone(tmp_path, key, caplog):
    player = WaitingAudio(tmp_path, tmp_path).player(config({"source": "custom", "file": key}), call="c1")
    assert player.name == "hold tone"
    assert "hold tone" in caplog.text


def test_a_missing_message_is_left_out(tmp_path):
    choice = {"source": "tone", "messages": [{"spoken": "aa" * 32}, {"upload": "bb" * 32}], "every": 30}
    player = WaitingAudio(tmp_path, tmp_path).player(config(choice))
    assert player.name == "hold tone" and player._messages == []


# ------------------------------------------------------------------ on a call


def aligned(track: str) -> list[bytes]:
    """The track as the player plays it once faded in: whole frames from the start of the loop."""
    pcm = track_pcm(track)
    return [pcm[i:i + FRAME_BYTES] for i in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES)]


def track_frames(track: str) -> set[bytes]:
    return set(aligned(track))


def audio_frames(writer) -> list[bytes]:
    return [payload for kind, payload in writer.frames() if kind == KIND_AUDIO]


class ComesBack(FakeBridge):
    async def notify(self, text):
        await super().notify(text)
        self.audio_out.put_nowait(b"\x10\x27" * 4800)  # Keeva is back: 0.2 s of speech at 24 kHz


def with_music(session, track="soft-acoustic", departments=None):
    session.waiting = WaitingAudio(None, None)
    session.ctx.config["waiting_audio"] = {
        "default": {"source": "music", "track": track, "messages": [], "every": 45},
        "departments": departments or {}}


async def test_a_warm_transfer_plays_the_departments_music_and_fades_when_keeva_is_back():
    bridge = ComesBack()
    session, reader, writer = build(bridge, transferer=FakeTransferer(ring_seconds=0.4, decision="declined"))
    with_music(session, departments={"billing": {"source": "music", "track": "calm-piano", "messages": [],
                                                 "every": 45}})
    task = asyncio.create_task(session.run())
    bridge.tool("request_warm_transfer", department="billing")
    await until(lambda: bridge.notes)
    await asyncio.sleep(0.3)
    piano = track_frames("calm-piano")
    frames = audio_frames(writer)
    played = [i for i, f in enumerate(frames) if f in piano]
    assert len(played) >= 20  # billing's own music, not the organisation's
    assert not any(f in track_frames("soft-acoustic") for f in frames)
    hang_up(reader)
    await asyncio.wait_for(task, 3)


async def test_the_music_fades_out_when_the_colleague_says_yes():
    bridge = FakeBridge()
    transferer = FakeTransferer(ring_seconds=0.3, decision=ACCEPTED)
    session, reader, writer = build(bridge, transferer=transferer)
    with_music(session)
    task = asyncio.create_task(session.run())
    bridge.tool("request_warm_transfer", department="billing")
    await asyncio.wait_for(task, 3)
    frames = audio_frames(writer)
    track = aligned("soft-acoustic")
    whole = [i for i, f in enumerate(frames) if f in track]
    assert len(whole) >= 20, "the music played"
    # After the last whole frame of music, it fades: the frames that follow are the next frames of the track at a
    # falling gain, never cut off at full volume.
    at = track.index(frames[whole[-1]])
    tail = frames[whole[-1] + 1:]
    gains = []
    for n, frame in enumerate(tail[:FADE_FRAMES]):
        source = samples(track[(at + 1 + n) % len(track)])
        gains.append(float(np.dot(samples(frame), source) / max(np.dot(source, source), 1e-12)))
    assert len(gains) >= 3 and all(0 <= g < 1 for g in gains) and gains == sorted(gains, reverse=True)
    assert session.transferred_to == "1001"


async def test_a_takeover_plays_the_organisations_music_while_the_extension_rings():
    bridge = FakeBridge()
    transferer = FakeTransferer(ring_seconds=0.4, answer=False)
    session, reader, writer = build(bridge, transferer=transferer)
    with_music(session, track="light-corporate")
    call = asyncio.create_task(session.run())
    await until(lambda: any(t.get_name() == "silence" for t in session._tasks))
    task = session.put_through_task("100", by="Sam", reason="taken")
    await until(lambda: session._hold)
    await asyncio.sleep(0.3)
    corporate = track_frames("light-corporate")
    assert sum(f in corporate for f in audio_frames(writer)) >= 20
    await asyncio.wait({task}, timeout=3)
    hang_up(reader)
    await asyncio.wait_for(call, 3)


async def test_a_waiting_test_call_plays_then_hangs_up_and_reports_back(tmp_path):
    from telephony.call_session import CallContext
    from telephony.service import TelephonyService

    class Backend:
        def __init__(self):
            self.finished = []

        async def finish_test_call(self, tenant_id, call_uuid):
            self.finished.append((tenant_id, call_uuid))
            return True

    backend = Backend()
    service = TelephonyService(backend, lambda config: None, None, None, timing=FAST, notice_dir=tmp_path,
                               waiting_dir=tmp_path)
    uuid = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f61"
    from datetime import datetime

    service.pending[uuid] = CallContext(
        call_uuid=uuid, tenant_id=7, caller_id="Keevah test call", channel="PJSIP/x", trunk="acme-pbx",
        config={"tenant_id": 7, "waiting_test": {"department": None, "seconds": 1},
                "waiting_audio": {"default": {"source": "music", "track": "ambient"}, "departments": {}}},
        started_at=datetime(2026, 11, 10))
    reader = asyncio.StreamReader()
    import uuid as uuidlib

    reader.feed_data(encode_frame(KIND_UUID, uuidlib.UUID(uuid).bytes))
    writer = FakeWriter()
    await asyncio.wait_for(service.handle_audiosocket(reader, writer), 5)
    frames = [p for k, p in writer.frames() if k == KIND_AUDIO]
    ambient = track_frames("ambient")
    assert sum(f in ambient for f in frames) >= 50 and writer.closed
    assert backend.finished == [(7, uuid)]
    assert (await service.call_ended({"agi_arg_1": uuid})) == {"KEEVAH_END": "hangup"}


# ------------------------------------------------------------------ how long the caller waited (reports)


async def test_the_wait_during_a_warm_transfer_is_recorded():
    bridge = ComesBack()
    session, reader, _ = build(bridge, transferer=FakeTransferer(ring_seconds=0.8, decision="declined"))
    task = asyncio.create_task(session.run())
    bridge.tool("request_warm_transfer", department="billing")
    await until(lambda: bridge.notes, timeout=3)
    await until(lambda: not session._hold)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert payload["transfer_wait_seconds"] == 1  # rang 0.8 s, then Keeva came back: about 0.85 s
    assert_valid_ingest(payload)


async def test_waits_add_up_across_a_transfer_and_a_missed_takeover():
    bridge = ComesBack()
    session, reader, _ = build(bridge, transferer=FakeTransferer(ring_seconds=0.8, decision="declined"))
    call = asyncio.create_task(session.run())
    bridge.tool("request_warm_transfer", department="billing")
    await until(lambda: bridge.notes, timeout=3)
    await until(lambda: not session._hold)
    session.transferer.answer = False  # the takeover rings 0.8 s and nobody answers
    assert await asyncio.wait_for(session.put_through_task("100", by="Sam", reason="taken"), 3) == "no_answer"
    hang_up(reader)
    assert (await asyncio.wait_for(call, 3))["transfer_wait_seconds"] == 2  # about 1.7 s


async def test_an_answered_takeover_records_the_wait_until_it_was_answered():
    session, _reader, _ = build(FakeBridge(), transferer=FakeTransferer(ring_seconds=0.8, decision=ACCEPTED))
    call = asyncio.create_task(session.run())
    await until(lambda: any(t.get_name() == "silence" for t in session._tasks))
    task = session.put_through_task("100", by="Sam Lee", reason="taken")
    await asyncio.wait({task}, timeout=3)
    payload = await asyncio.wait_for(call, 3)
    assert payload["transferred_to_extension"] == "100" and payload["transfer_wait_seconds"] == 1


@pytest.mark.parametrize("end", ["caller hangs up", "service restarts"])
async def test_a_wait_cut_short_is_still_recorded(end):
    session, reader, _ = build(FakeBridge(), transferer=FakeTransferer(answer=None))  # rings until cancelled
    task = asyncio.create_task(session.run())
    session.bridge.tool("request_warm_transfer", department="billing")
    await until(lambda: session._hold)
    await asyncio.sleep(0.8)
    if end == "caller hangs up":
        hang_up(reader)
        payload = await asyncio.wait_for(task, 3)
    else:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 3)
        payload = session.backend.ingested[-1][1]
    assert payload["transfer_wait_seconds"] == 1


async def test_a_cold_transfer_has_no_wait_keeva_can_measure():
    session, _reader, _ = build(FakeBridge())
    with_options(session, billing={"transfer": "cold", "send_notes": "never"})
    task = asyncio.create_task(session.run())
    session.bridge.tool("request_warm_transfer", department="billing")
    assert "transfer_wait_seconds" not in await asyncio.wait_for(task, 3)
