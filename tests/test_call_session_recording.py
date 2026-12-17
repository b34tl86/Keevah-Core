"""Call recording in a call (#32): the Keeva part of the call is recorded when the organisation switched it on, thrown
away for an excluded department, ended at a transfer, and nothing about it can change or delay the call."""
import asyncio
import base64
import time

import pytest

from telephony import call_session
from telephony.audiosocket import KIND_AUDIO, encode_frame
from telephony.recorder import Recorder
from tests.test_call_session import (UUID, FakeBridge, FakeTransferer, assert_valid_ingest, build, hang_up, notice_audio,
                                     until, with_options)
from tests.test_recorder import FFMPEG, STALL, encoder, needs_ffmpeg

CALLER_FRAME = b"\x01\x02" * 160  # 20 ms of the caller at 8 kHz
ON = {"enabled": True, "excluded_departments": []}


class FakeRecorder:
    """Records what the call does with it; each feed notes whether the caller had been handed over by then."""

    def __init__(self, ogg=b"OggS-recording", seconds=3, start_error=None, feed_error=None, finish_error=None,
                 finish_hangs=False, truncated=False, start_hangs=False):
        self.session = None
        self.ogg, self.seconds, self.truncated = ogg, seconds, truncated
        self.start_error, self.feed_error, self.finish_error = start_error, feed_error, finish_error
        self.finish_hangs, self.start_hangs = finish_hangs, start_hangs
        self.failure: str | None = None
        self.started = False
        self.caller, self.keeva, self.discards = [], [], []
        self.writer_closed_at_finish = None
        self.finished = False

    async def start(self):
        self.started = True
        if self.start_error:
            raise self.start_error
        if self.start_hangs:
            await asyncio.Event().wait()

    def _fed(self, into, pcm):
        into.append((pcm, self.session.transferred_to))
        if self.feed_error:
            raise self.feed_error

    def feed_caller(self, pcm):
        self._fed(self.caller, pcm)

    def feed_keeva(self, pcm):
        self._fed(self.keeva, pcm)

    def discard(self, reason):
        self.discards.append(reason)
        self.failure = self.failure or reason

    async def finish(self):
        self.finished = True
        self.writer_closed_at_finish = self.session.writer.closed
        if self.finish_hangs:
            await asyncio.Event().wait()
        if self.finish_error:
            raise self.finish_error
        return None if self.failure else self.ogg


def recording(session, fake=None, setting=ON):
    """Recording on for this call (as the backend's config sends it), with `fake` as its recorder."""
    session.ctx.config["recording"] = dict(setting)
    fake = fake or FakeRecorder()
    fake.session = session
    session.recorder_factory = lambda: fake
    return fake


def no_recorder():
    raise AssertionError("no recorder may be made when recording is off")


async def talk_then_hang_up(session, reader, frames=5):
    task = asyncio.create_task(session.run())
    for _ in range(frames):
        reader.feed_data(encode_frame(KIND_AUDIO, CALLER_FRAME))
        await asyncio.sleep(0.01)
    hang_up(reader)
    return await asyncio.wait_for(task, 3)


# ------------------------------------------------------------ on and off


async def test_a_recorded_call_sends_its_recording_with_the_record():
    bridge = FakeBridge()
    session, reader, _ = build(bridge, notice=notice_audio(5))
    session.ctx.config["noise_reduction"] = False
    fake = recording(session)
    bridge.audio_out.put_nowait(b"\x10\x00" * 2400)  # Keeva speaks
    payload = await talk_then_hang_up(session, reader)
    assert fake.started and fake.finished
    assert payload["recording"] == base64.b64encode(b"OggS-recording").decode()  # the file itself, as the backend takes it
    assert "recording_note" not in payload
    assert [pcm for pcm, _ in fake.caller] == [CALLER_FRAME] * 5  # what the caller's line carried, as it came
    assert fake.keeva and all(len(pcm) == 320 for pcm, _ in fake.keeva)  # what the caller heard, the notice first
    assert fake.keeva[0][0] == notice_audio(1)


@pytest.mark.parametrize("setting", [None, {"enabled": False, "excluded_departments": ["billing"]}, "yes", {}])
async def test_with_recording_off_nothing_is_recorded_and_the_record_is_as_before(setting):
    session, reader, _ = build()
    if setting is not None:
        session.ctx.config["recording"] = setting
    session.recorder_factory = no_recorder
    payload = await talk_then_hang_up(session, reader)
    assert "recording" not in payload and "recording_note" not in payload
    assert_valid_ingest(payload)


async def test_a_recording_that_stopped_at_its_limit_is_kept_and_says_so():
    session, reader, _ = build()
    recording(session, FakeRecorder(seconds=7200, truncated=True))
    payload = await talk_then_hang_up(session, reader)
    assert payload["recording"] == base64.b64encode(b"OggS-recording").decode() and payload["recording_note"] == "too long"


@pytest.mark.parametrize("failure", ["ffmpeg is not installed", "the recording failed"])
async def test_a_recording_that_failed_says_why(failure):
    session, reader, _ = build()
    fake = recording(session)
    fake.failure = failure
    payload = await talk_then_hang_up(session, reader)
    assert "recording" not in payload and payload["recording_note"] == failure
    assert payload["disposition"] == "abandoned"


# ------------------------------------------------------------ excluded departments


async def test_a_transfer_to_an_excluded_department_discards_the_recording():
    bridge = FakeBridge()
    session, reader, _ = build(bridge, transferer=FakeTransferer(answer=False))
    fake = recording(session, setting={"enabled": True, "excluded_departments": ["billing"]})
    task = asyncio.create_task(session.run())
    bridge.tool("request_warm_transfer", department="billing")
    await until(lambda: bridge.notes)  # nobody answered: Keeva is back with the caller
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert fake.discards == ["an excluded department"]
    assert "recording" not in payload and payload["recording_note"] == "an excluded department"


async def test_an_excluded_department_noted_on_the_call_discards_the_recording():
    bridge = FakeBridge()
    session, reader, _ = build(bridge)
    fake = recording(session, setting={"enabled": True, "excluded_departments": ["billing"]})
    task = asyncio.create_task(session.run())
    bridge.tool("collect_caller_info", caller_name="John", department="billing")
    await until(lambda: bridge.tool_results)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert fake.discards == ["an excluded department"] and payload["recording_note"] == "an excluded department"


async def test_a_person_in_an_excluded_department_discards_the_recording():
    bridge = FakeBridge()
    session, reader, _ = build(bridge, transferer=FakeTransferer(answer=False))
    session.ctx.config["staff_directory"] = [{"name": "Sara", "extension": "201", "department": "billing"}]
    fake = recording(session, setting={"enabled": True, "excluded_departments": ["billing"]})
    task = asyncio.create_task(session.run())
    bridge.tool("transfer_to_person", person="Sara")
    await until(lambda: bridge.notes)
    hang_up(reader)
    await asyncio.wait_for(task, 3)
    assert fake.discards == ["an excluded department"]


async def test_other_departments_are_recorded():
    bridge = FakeBridge()
    session, reader, _ = build(bridge, transferer=FakeTransferer(answer=False))
    with_options(session)  # billing and support
    fake = recording(session, setting={"enabled": True, "excluded_departments": ["support", "Billing "]})
    task = asyncio.create_task(session.run())
    bridge.tool("collect_caller_info", department="billing")
    bridge.tool("request_warm_transfer", department="billing")
    await until(lambda: bridge.notes)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert fake.discards == [] and "recording" in payload  # names match exactly, as departments do everywhere


# ------------------------------------------------------------ the transfer ends it


@pytest.mark.parametrize("style", ["warm", "cold"])
async def test_nothing_is_recorded_once_the_caller_is_handed_over(style):
    bridge = FakeBridge()
    transferer = FakeTransferer(decision="accepted")
    session, reader, _ = build(bridge, transferer=transferer)
    session.ctx.config["noise_reduction"] = False
    with_options(session, billing={"transfer": style})
    fake = recording(session)

    def bridged():  # the caller's audio carries on for a moment as Asterisk takes them
        for _ in range(5):
            reader.feed_data(encode_frame(KIND_AUDIO, CALLER_FRAME))
        reader.feed_eof()

    transferer.on_bridge = bridged
    if style == "cold":
        real_cold = transferer.cold_transfer

        async def cold(channel, extension, *, moh=None):
            done = await real_cold(channel, extension, moh=moh)
            for _ in range(5):
                reader.feed_data(encode_frame(KIND_AUDIO, CALLER_FRAME))
            await asyncio.sleep(0.1)  # Keeva's pacer is still running
            reader.feed_eof()
            return done

        transferer.cold_transfer = cold
    bridge.audio_out.put_nowait(b"\x10\x00" * 2400)  # Keeva speaks first
    task = asyncio.create_task(session.run())
    for _ in range(3):
        reader.feed_data(encode_frame(KIND_AUDIO, CALLER_FRAME))
    await asyncio.sleep(0.05)
    bridge.tool("request_warm_transfer", department="billing")
    payload = await asyncio.wait_for(task, 3)
    assert payload["transferred_to_extension"] == "1001"
    assert fake.caller and fake.keeva
    assert all(handed_over is None for _, handed_over in fake.caller + fake.keeva)
    assert "recording" in payload


# ------------------------------------------------------------ never in the call's way


async def test_a_recorder_that_breaks_at_the_end_never_changes_the_call():
    session, reader, writer = build()
    fake = recording(session, FakeRecorder(finish_error=RuntimeError("ffmpeg exploded")))
    payload = await talk_then_hang_up(session, reader)
    assert fake.writer_closed_at_finish is True  # the caller's line was let go first
    assert payload["disposition"] == "abandoned" and payload["end_reason"] == "caller_hangup"
    assert "recording" not in payload and payload["recording_note"] == "the recording failed"


async def test_a_recorder_that_hangs_at_the_end_is_given_up_on(monkeypatch):
    monkeypatch.setattr(call_session, "RECORDING_FINISH_SECONDS", 0.2)
    session, reader, _ = build()
    fake = recording(session, FakeRecorder(finish_hangs=True))
    began = time.monotonic()
    payload = await talk_then_hang_up(session, reader)
    assert time.monotonic() - began < 2
    assert fake.writer_closed_at_finish is True
    assert payload["recording_note"] == "the recording failed"


async def test_starting_and_finishing_share_one_deadline(monkeypatch):
    monkeypatch.setattr(call_session, "RECORDING_FINISH_SECONDS", 0.5)
    session, reader, writer = build()
    fake = recording(session, FakeRecorder(start_hangs=True, finish_hangs=True))
    task = asyncio.create_task(session.run())
    await until(lambda: fake.started)
    hang_up(reader)
    await until(lambda: writer.closed)
    began = time.monotonic()
    payload = await asyncio.wait_for(task, 3)
    assert time.monotonic() - began < 0.85  # one 0.5 s deadline, not two after each other
    assert payload["recording_note"] == "the recording failed" and fake.discards == ["the recording failed"]


class StartsThenHangs(Recorder):
    """A recorder whose encoder is running, but whose start() never returns."""

    async def start(self):
        await super().start()
        await asyncio.Event().wait()


async def assert_cleaned_up(session, recorder):
    await asyncio.sleep(0.3)
    assert recorder._proc is not None and recorder._proc.returncode is not None  # the encoder was killed
    assert all(t.done() for t in recorder._tasks)
    assert session._recorder_starting.done()


async def test_a_call_cancelled_while_its_recording_starts_leaves_no_encoder_behind(tmp_path):
    session, reader, writer = build()
    session.ctx.config["recording"] = dict(ON)
    recorder = StartsThenHangs(encoder(tmp_path))
    session.recorder_factory = lambda: recorder
    task = asyncio.create_task(session.run())
    await until(lambda: recorder._proc is not None)
    hang_up(reader)
    await until(lambda: writer.closed)
    await asyncio.sleep(0.05)  # waiting for the start, in the teardown
    task.cancel()  # the service is shutting down
    with pytest.raises(asyncio.CancelledError):
        await task
    await assert_cleaned_up(session, recorder)


async def test_a_call_cancelled_while_its_recording_finishes_leaves_no_encoder_behind(tmp_path):
    session, reader, _ = build()
    session.ctx.config["recording"] = dict(ON)
    recorder = Recorder(encoder(tmp_path, STALL))  # finish() waits for it
    session.recorder_factory = lambda: recorder
    task = asyncio.create_task(session.run())
    await until(lambda: recorder._proc is not None)
    hang_up(reader)
    await until(lambda: recorder._finished)
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await assert_cleaned_up(session, recorder)


async def test_a_recorder_that_breaks_while_starting_or_feeding_never_touches_the_call():
    bridge = FakeBridge()
    session, reader, _ = build(bridge)
    session.ctx.config["noise_reduction"] = False
    recording(session, FakeRecorder(start_error=OSError("no"), feed_error=RuntimeError("full")))
    bridge.audio_out.put_nowait(b"\x10\x00" * 2400)
    payload = await talk_then_hang_up(session, reader)
    assert len(bridge.sent_audio) == 5  # every caller frame still reached Keeva
    assert payload["disposition"] == "abandoned"
    assert payload["recording_note"] == "the recording failed"


async def test_ending_the_call_on_purpose_hangs_up_before_the_recording_is_finished():
    bridge = FakeBridge()
    session, reader, writer = build(bridge)
    hung_up = []
    session.on_hang_up = lambda: hung_up.append(writer.closed)
    fake = recording(session)
    task = asyncio.create_task(session.run())
    bridge.tool("end_call")
    payload = await asyncio.wait_for(task, 3)
    assert hung_up == [False] and fake.writer_closed_at_finish is True
    assert payload["end_reason"] == "end_call" and "recording" in payload


async def test_the_recording_setting_is_read_once_as_the_call_starts():
    bridge = FakeBridge()
    session, reader, _ = build(bridge)
    fake = recording(session)
    task = asyncio.create_task(session.run())
    await until(lambda: fake.started)
    # Changed on the dashboard mid-call: this call goes on as it began.
    session.ctx.config["recording"] = {"enabled": False, "excluded_departments": ["billing"]}
    bridge.tool("collect_caller_info", department="billing")
    await until(lambda: bridge.tool_results)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert fake.discards == [] and "recording" in payload


async def test_switching_recording_on_mid_call_does_not_start_it():
    bridge = FakeBridge()
    session, reader, _ = build(bridge)
    session.recorder_factory = no_recorder
    task = asyncio.create_task(session.run())
    await asyncio.sleep(0.05)
    session.ctx.config["recording"] = dict(ON)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert "recording" not in payload and "recording_note" not in payload


# ------------------------------------------------------------ with the real recorder


async def test_a_call_with_the_real_recorder_sends_the_mix(tmp_path):
    """The recorder itself, with a stand-in encoder that hands the stereo mix straight back."""
    bridge = FakeBridge()
    session, reader, _ = build(bridge)
    session.ctx.config["noise_reduction"] = False
    session.ctx.config["recording"] = dict(ON)
    session.recorder_factory = lambda: Recorder(encoder(tmp_path))
    payload = await talk_then_hang_up(session, reader, frames=10)
    raw = base64.b64decode(payload["recording"])
    assert len(raw) % 4 == 0 and raw.count(CALLER_FRAME[:2] + b"\x00\x00") >= 10 * 160 // 2


# ------------------------------------------------------------ the backend takes what the call sends


def _stored(db, tenant):
    from sqlalchemy import select  # noqa: PLC0415

    from backend.models import CallLog  # noqa: PLC0415
    return db.scalar(select(CallLog).where(CallLog.tenant_id == tenant.id, CallLog.call_uuid == UUID))


@pytest.mark.parametrize("truncated", [False, True])
async def test_a_recorded_calls_record_is_accepted_and_its_recording_stored(client, db, tenant, tmp_path, monkeypatch,
                                                                         truncated):
    """The payload exactly as CallSession builds it, through the real ingest: the backend stores the file and the
    call's detail says recorded (with the note for one cut short)."""
    from backend.config import settings  # noqa: PLC0415
    from backend.services import call_recording  # noqa: PLC0415
    from tests.test_call_recording_store import _ogg  # noqa: PLC0415
    from tests.test_internal_router import SECRET  # noqa: PLC0415
    monkeypatch.setattr(settings, "recordings_dir", str(tmp_path / "recordings"))
    session, reader, _ = build()
    recording(session, FakeRecorder(ogg=_ogg(5), truncated=truncated))
    payload = await talk_then_hang_up(session, reader)
    assert_valid_ingest(payload)
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET, json=payload)
    assert resp.status_code == 201, resp.text
    call = _stored(db, tenant)
    assert call_recording.read(tenant.id, call.recording_name) == _ogg(5)
    assert call_recording.block(call) == {"state": "recorded", "seconds": 5,
                                          "reason": "too long" if truncated else None}


async def test_a_call_with_no_recording_is_accepted_with_its_reason(client, db, tenant, tmp_path, monkeypatch):
    from backend.config import settings  # noqa: PLC0415
    from backend.services import call_recording  # noqa: PLC0415
    from tests.test_internal_router import SECRET  # noqa: PLC0415
    monkeypatch.setattr(settings, "recordings_dir", str(tmp_path / "recordings"))
    session, reader, _ = build()
    fake = recording(session)
    fake.failure = "ffmpeg is not installed"
    payload = await talk_then_hang_up(session, reader)
    assert_valid_ingest(payload)
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET, json=payload)
    assert resp.status_code == 201, resp.text
    assert call_recording.block(_stored(db, tenant)) == {"state": "not_recorded", "seconds": None,
                                                         "reason": "ffmpeg is not installed"}


@needs_ffmpeg
async def test_a_real_recording_is_accepted_by_the_backend(client, db, tenant, tmp_path, monkeypatch):
    """ffmpeg's own Ogg Opus, from a call, through the real ingest: stored, and its length read from the file."""
    from backend.config import settings  # noqa: PLC0415
    from backend.services import call_recording  # noqa: PLC0415
    from tests.test_internal_router import SECRET  # noqa: PLC0415
    monkeypatch.setattr(settings, "recordings_dir", str(tmp_path / "recordings"))
    session, reader, _ = build()
    session.ctx.config["recording"] = dict(ON)
    session.recorder_factory = lambda: Recorder(FFMPEG)
    task = asyncio.create_task(session.run())
    for _ in range(75):  # a second and a half of the caller
        reader.feed_data(encode_frame(KIND_AUDIO, CALLER_FRAME))
        await asyncio.sleep(0.02)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 10)
    assert isinstance(payload["recording"], str)
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET, json=payload)
    assert resp.status_code == 201, resp.text
    call = _stored(db, tenant)
    assert call_recording.read(tenant.id, call.recording_name)[:4] == b"OggS"
    block = call_recording.block(call)
    assert block["state"] == "recorded" and block["seconds"] >= 1


async def test_a_call_that_fails_before_its_teardown_leaves_no_recorder_running(monkeypatch):
    """However run() is left (here a step before the teardown raises), the recorder is thrown away: no encoder or mixer
    is left running for the rest of its two hours."""
    session, reader, _ = build()
    fake = recording(session)

    async def broken():
        raise RuntimeError("stopping the tools failed")
    monkeypatch.setattr(session, "_stop_tools", broken)
    task = asyncio.create_task(session.run())
    await asyncio.sleep(0.05)
    hang_up(reader)
    with pytest.raises(RuntimeError):
        await asyncio.wait_for(task, 3)
    assert fake.discards == [call_session.RECORDING_FAILED]  # given up: its encoder killed, nothing kept


async def test_a_recorded_call_whose_record_is_refused_is_dead_lettered_sealed_with_its_recording(tmp_path):
    import json

    from backend.services.crypto import decrypt_value
    from tests.test_call_session import FakeBackend

    session, reader, _ = build(backend=FakeBackend(ingest_ok=False), dead_letter_dir=tmp_path)
    recording(session)
    payload = await talk_then_hang_up(session, reader)
    (path,) = tmp_path.iterdir()
    raw = path.read_text()
    assert payload["recording"] not in raw
    assert json.loads(decrypt_value(raw)) == {"tenant_id": 7, "payload": payload}


async def test_the_callers_side_is_not_recorded_while_a_dial_out_pin_is_keyed_in():
    """A trunk that carries keypad tones in the audio would put a staff PIN on the recording: the caller's side is
    left out (silence) while a PIN is being asked for and keyed in; Keeva's side carries on."""
    session, _reader, _ = build()
    fake = recording(session)
    session._recorder = fake
    session._pin_keys = asyncio.Queue()  # as _dial_out and _meeting_pin set it while the PIN is collected
    collecting = asyncio.create_task(session._collect_pin())
    await asyncio.sleep(0)
    session._record(True, b"\x05\x00" * 160)  # the keypad tones, in-band
    session._record(False, b"\x06\x00" * 160)
    for key in "12#":
        session._pin_keys.put_nowait(key)
    assert await asyncio.wait_for(collecting, 1) == "12"
    session._pin_keys = None
    session._record(True, CALLER_FRAME)
    assert [pcm for pcm, _ in fake.caller] == [CALLER_FRAME]
    assert [pcm for pcm, _ in fake.keeva] == [b"\x06\x00" * 160]
