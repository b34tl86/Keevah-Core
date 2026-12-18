"""The call recorder (telephony/recorder.py, #32): caller left, Keeva right, piped to ffmpeg as Opus. Whatever goes wrong,
it never raises and never blocks the call; a failure is a reason the call log shows."""
import asyncio
import math
import shutil
import stat
import struct
import subprocess
import sys
import time

import numpy as np
import pytest

from telephony.recorder import Recorder

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg is not installed here")

COPY = "import sys\nwhile chunk := sys.stdin.buffer.read1(65536):\n    sys.stdout.buffer.write(chunk)\n    sys.stdout.buffer.flush()\n"
STALL = "import time\ntime.sleep(3600)\n"  # never reads what it's sent


def encoder(tmp_path, body: str = COPY, name: str = "fake-ffmpeg") -> str:
    """A stand-in for ffmpeg: a Python script that ignores ffmpeg's arguments."""
    path = tmp_path / name
    path.write_text(f"#!{sys.executable}\n{body}")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


def tone(freq: float, frames: int = 1, level: int = 8000) -> bytes:
    """`frames` 20 ms frames of a sine at 8 kHz."""
    n = 160 * frames
    return struct.pack(f"<{n}h", *(int(level * math.sin(2 * math.pi * freq * i / 8000)) for i in range(n)))


def channels(raw: bytes) -> tuple[np.ndarray, np.ndarray]:
    stereo = np.frombuffer(raw, "<i2").reshape(-1, 2).astype(np.float64)
    return stereo[:, 0], stereo[:, 1]


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0


async def feed_live(recorder: Recorder, seconds: float, caller: bool = True, keeva: bool = True) -> None:
    """Both sides at the pace a call sends them: a 20 ms frame each, every 20 ms."""
    for _ in range(int(seconds * 50)):
        if caller:
            recorder.feed_caller(tone(440))
        if keeva:
            recorder.feed_keeva(tone(1000))
        await asyncio.sleep(0.02)


def decode(ogg: bytes) -> tuple[int, bytes]:
    """(channels, 8 kHz s16le PCM) of an encoded recording, as ffmpeg reads it."""
    probe = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=channels", "-of", "csv=p=0", "-i", "pipe:0"],
                           input=ogg, capture_output=True, check=True)
    pcm = subprocess.run([FFMPEG, "-v", "error", "-i", "pipe:0", "-f", "s16le", "-ar", "8000", "pipe:1"],
                         input=ogg, capture_output=True, check=True)
    return int(probe.stdout.decode().strip()), pcm.stdout


# ------------------------------------------------------------ with ffmpeg itself


@needs_ffmpeg
async def test_both_sides_are_recorded_on_their_own_channels():
    recorder = Recorder(FFMPEG)
    await recorder.start()
    await feed_live(recorder, 1.0)
    ogg = await recorder.finish()
    assert recorder.failure is None and ogg and ogg[:4] == b"OggS"
    count, pcm = decode(ogg)
    assert count == 2
    left, right = channels(pcm)
    assert rms(left) > 500 and rms(right) > 500
    assert recorder.seconds >= 1


@needs_ffmpeg
async def test_the_caller_is_left_and_keeva_right():
    recorder = Recorder(FFMPEG)
    await recorder.start()
    await feed_live(recorder, 1.0, keeva=False)  # only the caller speaks
    _, pcm = decode(await recorder.finish())
    left, right = channels(pcm)
    assert rms(left) > 500 and rms(right) < rms(left) / 10

    recorder = Recorder(FFMPEG)
    await recorder.start()
    await feed_live(recorder, 1.0, caller=False)  # only Keeva
    _, pcm = decode(await recorder.finish())
    left, right = channels(pcm)
    assert rms(right) > 500 and rms(left) < rms(right) / 10


@needs_ffmpeg
async def test_an_abrupt_end_still_gives_a_playable_file():
    recorder = Recorder(FFMPEG)
    await recorder.start()
    recorder.feed_caller(tone(440, frames=3))
    recorder.feed_keeva(tone(1000, frames=3))
    await asyncio.sleep(0.05)
    ogg = await recorder.finish()  # mid-sentence: the caller hung up
    assert ogg and recorder.failure is None
    count, pcm = decode(ogg)
    assert count == 2 and len(pcm) > 0


# ------------------------------------------------------------ what can go wrong


async def test_without_ffmpeg_nothing_is_recorded_and_nothing_breaks():
    recorder = Recorder(None)
    await recorder.start()
    assert recorder.failure == "ffmpeg is not installed"
    recorder.feed_caller(tone(440))
    recorder.feed_keeva(tone(1000))
    assert await recorder.finish() is None
    assert recorder.failure == "ffmpeg is not installed" and recorder.seconds == 0


async def test_an_encoder_that_cannot_be_started_is_a_failed_recording(tmp_path):
    recorder = Recorder(str(tmp_path / "no-such-ffmpeg"))
    await recorder.start()
    recorder.feed_caller(tone(440))
    assert await recorder.finish() is None
    assert recorder.failure == "the recording failed"


async def test_the_encoder_dying_mid_call_is_a_failed_recording(tmp_path):
    recorder = Recorder(encoder(tmp_path))
    await recorder.start()
    await feed_live(recorder, 0.1)
    recorder._proc.kill()
    await feed_live(recorder, 0.2)  # the call goes on: feeding still never raises
    assert await recorder.finish() is None
    assert recorder.failure == "the recording failed"


async def test_a_discarded_recording_is_thrown_away_with_its_reason(tmp_path):
    recorder = Recorder(encoder(tmp_path))
    await recorder.start()
    await feed_live(recorder, 0.1)
    proc = recorder._proc
    recorder.discard("an excluded department")
    recorder.feed_caller(tone(440))
    recorder.feed_keeva(tone(1000))
    assert await recorder.finish() is None
    assert recorder.failure == "an excluded department"
    assert proc.returncode is not None  # the encoder is gone, and what it had with it
    recorder.discard("something else")
    assert recorder.failure == "an excluded department"  # the first reason stays


async def test_a_recording_stops_at_its_limit_and_keeps_what_it_has(tmp_path):
    recorder = Recorder(encoder(tmp_path), max_seconds=1, tick=0.002)
    await recorder.start()
    for _ in range(200):
        recorder.feed_caller(tone(440))
        recorder.feed_keeva(tone(1000))
        await asyncio.sleep(0.002)
    raw = await recorder.finish()
    assert recorder.failure is None and recorder.truncated
    assert recorder.seconds == 1
    assert len(raw) == 8000 * 2 * 2  # one second of 8 kHz 16-bit stereo, as the copying encoder sends it back


async def test_feeding_never_waits_for_a_stalled_encoder(tmp_path):
    recorder = Recorder(encoder(tmp_path, STALL), tick=0.001, finish_timeout=0.5)
    await recorder.start()
    slowest = 0.0
    for _ in range(2000):  # far more than the pipe and the queue hold
        for feed in (recorder.feed_caller, recorder.feed_keeva):
            began = time.perf_counter()
            feed(tone(440))
            slowest = max(slowest, time.perf_counter() - began)
        await asyncio.sleep(0)
    await asyncio.sleep(0.2)
    assert slowest < 0.005
    began = time.monotonic()
    assert await recorder.finish() is None  # it can't be finished: given up on, not waited for
    assert time.monotonic() - began < 3
    assert recorder.failure == "the recording failed"


async def test_the_stereo_mix_pairs_the_two_sides_frame_by_frame(tmp_path):
    """With the copying encoder the output is the mix itself: caller on the left, Keeva on the right, silence for a
    quiet side."""
    recorder = Recorder(encoder(tmp_path))
    await recorder.start()
    await feed_live(recorder, 0.4, keeva=False)
    raw = await recorder.finish()
    left, right = channels(raw)
    assert rms(left) > 1000 and not right.any()


async def test_finish_twice_and_feeding_after_finish_are_harmless(tmp_path):
    recorder = Recorder(encoder(tmp_path))
    await recorder.start()
    await feed_live(recorder, 0.1)
    first = await recorder.finish()
    recorder.feed_caller(tone(440))
    recorder.feed_keeva(tone(1000))
    assert first and await recorder.finish() == first
    assert recorder._proc.returncode is not None


async def test_an_odd_byte_never_shifts_the_samples(tmp_path):
    recorder = Recorder(encoder(tmp_path))
    await recorder.start()
    recorder.feed_caller(tone(300)[:-1])  # a frame ending in half a sample: that half is dropped...
    recorder.feed_caller(tone(440))  # ...so the next frame's samples aren't shifted by a byte
    await asyncio.sleep(0.1)
    left, _ = channels(await recorder.finish())
    samples = left.astype("<i2").tobytes()
    assert any(samples[i:i + 320] == tone(440) for i in range(0, len(samples) - 319, 2))  # on a sample boundary


async def test_finish_without_start_is_harmless(tmp_path):
    recorder = Recorder(encoder(tmp_path))
    recorder.feed_caller(tone(440))
    assert await recorder.finish() is None


def _slow_spawn(monkeypatch) -> asyncio.Event:
    """The encoder starts only once the returned event is set (a busy server)."""
    import telephony.recorder as recorder_module

    spawn = asyncio.Event()
    real = asyncio.create_subprocess_exec

    async def slow(*args, **kwargs):
        await spawn.wait()
        return await real(*args, **kwargs)
    monkeypatch.setattr(recorder_module.asyncio, "create_subprocess_exec", slow)
    return spawn


async def test_audio_fed_while_the_encoder_starts_slowly_is_kept_up_to_five_seconds(tmp_path, monkeypatch):
    """The notice is the recording's first words: an encoder slow to start must not clip it."""
    spawn = _slow_spawn(monkeypatch)
    recorder = Recorder(encoder(tmp_path))
    starting = asyncio.create_task(recorder.start())
    await asyncio.sleep(0)
    recorder.feed_caller(tone(300))  # the notice's first moment
    recorder.feed_keeva(tone(1000))
    for _ in range(199):  # four seconds in all, before the encoder runs
        recorder.feed_caller(tone(440))
        recorder.feed_keeva(tone(1000))
    spawn.set()
    await starting
    raw = await recorder.finish()
    assert recorder.failure is None
    assert len(raw) >= 200 * 640  # every frame of both sides, as 8 kHz 16-bit stereo
    left, right = channels(raw)
    assert left[:160].astype("<i2").tobytes() == tone(300) and right[:160].astype("<i2").tobytes() == tone(1000)


async def test_audio_before_the_encoder_starts_is_bounded(tmp_path, monkeypatch):
    import telephony.recorder as recorder_module

    spawn = _slow_spawn(monkeypatch)
    recorder = Recorder(encoder(tmp_path))
    starting = asyncio.create_task(recorder.start())
    await asyncio.sleep(0)
    for _ in range(500):  # ten seconds: more than is kept
        recorder.feed_caller(tone(440))
    assert len(recorder._caller) == recorder_module.STARTUP_FRAMES * 320
    spawn.set()
    await starting
    await recorder.finish()
