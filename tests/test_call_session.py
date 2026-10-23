import asyncio
import json
import struct
from datetime import datetime

import pytest

from backend.schemas.call_log import CallLogIngest
from telephony.audiosocket import KIND_AUDIO, KIND_HANGUP, encode_frame
from telephony.call_session import CallContext, CallSession, Timing
from telephony.gemini_audio_bridge import INTERRUPTED, ToolCall

UUID = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"
CHANNEL = "PJSIP/acme-trunk-00000001"
FAST = Timing(frame_interval=0.005, speech_start_timeout=0.05, drain_idle=0.03, drain_max=1.0, max_call=5.0)


class FakeBridge:
    def __init__(self, fail_connect=False):
        self.fail_connect = fail_connect
        self.audio_out: asyncio.Queue = asyncio.Queue()
        self.tool_calls: asyncio.Queue = asyncio.Queue()
        self.sent_audio, self.tool_results, self.notes = [], [], []
        self.transcripts: list[dict] = []
        self.closed = False

    async def connect(self, greet=True):
        if self.fail_connect:
            raise ConnectionError("Gemini unreachable")

    async def send_audio(self, pcm):
        self.sent_audio.append(pcm)

    async def _next(self, q):
        item = await q.get()
        if item is None:
            q.put_nowait(None)
        return item

    async def recv_audio(self):
        return await self._next(self.audio_out)

    async def get_tool_call(self):
        return await self._next(self.tool_calls)

    async def send_tool_result(self, call, result):
        self.tool_results.append((call.name, result))

    async def notify(self, text):
        self.notes.append(text)

    async def close(self):
        self.closed = True
        self.audio_out.put_nowait(None)
        self.tool_calls.put_nowait(None)

    def tool(self, name, **args):
        self.tool_calls.put_nowait(ToolCall(id=f"id-{name}", name=name, args=args))


class FakeWriter:
    def __init__(self):
        self.data = bytearray()
        self.closed = False

    def write(self, chunk):
        self.data.extend(chunk)

    async def drain(self):
        pass

    def close(self):
        self.closed = True

    async def wait_closed(self):
        pass

    def frames(self):
        out, i = [], 0
        while i < len(self.data):
            kind, length = struct.unpack(">BH", self.data[i:i + 3])
            out.append((kind, bytes(self.data[i + 3:i + 3 + length])))
            i += 3 + length
        return out


class FakeBackend:
    def __init__(self, ingest_ok=True):
        self.live, self.ingested = [], []
        self.ingest_ok = ingest_ok

    async def post_live(self, update):
        self.live.append(update)

    async def ingest(self, tenant_id, payload):
        self.ingested.append((tenant_id, payload))
        return self.ingest_ok


class FakeTransferer:
    def __init__(self, ok=True):
        self.ok = ok
        self.whispers, self.redirects = [], []

    async def prepare_whisper(self, call_uuid, text):
        self.whispers.append((call_uuid, text))
        return f"ai-whisper/{call_uuid}"

    async def redirect(self, channel, extension, whisper):
        self.redirects.append((channel, extension, whisper))
        return self.ok


async def summarizer(transcripts, info):
    return ("Caller asked about billing.", ["Send invoice copy"]) if transcripts else (None, [])


def build(bridge=None, transferer=None, backend=None, dead_letter_dir=None):
    ctx = CallContext(
        call_uuid=UUID, tenant_id=7, caller_id="+15550001111", channel=CHANNEL,
        config={"tenant_name": "Acme", "ai_persona_prompt": "Be kind.", "ai_fallback_extension": "100",
                "department_extensions": {"billing": "1001"}},
        started_at=datetime(2026, 10, 23, 10, 0, 0),
    )
    reader = asyncio.StreamReader()
    writer = FakeWriter()
    session = CallSession(
        ctx, bridge or FakeBridge(), reader, writer, backend or FakeBackend(), transferer or FakeTransferer(),
        summarizer, timing=FAST, dead_letter_dir=dead_letter_dir,
    )
    return session, reader, writer


def hang_up(reader):
    reader.feed_data(encode_frame(KIND_HANGUP))


def assert_valid_ingest(payload):
    CallLogIngest.model_validate(json.loads(json.dumps(payload)))


async def test_caller_audio_upsampled_and_forwarded_then_abandoned():
    bridge = FakeBridge()
    backend = FakeBackend()
    session, reader, _ = build(bridge, backend=backend)
    for _ in range(3):
        reader.feed_data(encode_frame(KIND_AUDIO, b"\x00\x01" * 160))
    hang_up(reader)
    payload = await asyncio.wait_for(session.run(), 3)
    assert len(bridge.sent_audio) == 3 and all(len(c) >= 638 for c in bridge.sent_audio)
    assert payload["disposition"] == "abandoned"
    assert backend.ingested == [(7, payload)]
    assert backend.live[0]["status"] == "answered" and backend.live[0]["caller_id"] == "+15550001111"
    assert bridge.closed
    assert_valid_ingest(payload)


async def test_model_audio_paced_into_320_byte_frames():
    bridge = FakeBridge()
    session, reader, writer = build(bridge)
    task = asyncio.create_task(session.run())
    bridge.audio_out.put_nowait(b"\x10\x00" * 1440)  # 60 ms at 24 kHz
    await asyncio.sleep(0.15)
    hang_up(reader)
    await asyncio.wait_for(task, 3)
    frames = writer.frames()
    assert frames and all(kind == KIND_AUDIO and len(p) == 320 for kind, p in frames)
    assert 2 <= len(frames) <= 4


async def test_barge_in_drops_queued_playback():
    bridge = FakeBridge()
    session, reader, writer = build(bridge)
    task = asyncio.create_task(session.run())
    bridge.audio_out.put_nowait(b"\x10\x00" * 24000)  # 1 s of speech
    await asyncio.sleep(0.02)
    bridge.audio_out.put_nowait(INTERRUPTED)
    await asyncio.sleep(0.1)
    hang_up(reader)
    await asyncio.wait_for(task, 3)
    assert len(writer.frames()) < 20  # 1 s would be 50 frames


async def test_collect_caller_info_updates_live_view_and_record():
    bridge = FakeBridge()
    backend = FakeBackend()
    session, reader, _ = build(bridge, backend=backend)
    bridge.transcripts = [{"speaker": "caller", "text": "It's John from Acme", "timestamp_ms": 900}]
    task = asyncio.create_task(session.run())
    bridge.tool("collect_caller_info", caller_name=" John Doe ", caller_company="Acme", intent="billing_inquiry",
                reference_number="INV-42")
    await asyncio.sleep(0.05)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert bridge.tool_results[0] == ("collect_caller_info", {"recorded": True})
    assert any(u.get("caller_name") == "John Doe" and u.get("intent") == "billing_inquiry" for u in backend.live)
    assert (payload["caller_name"], payload["caller_company"], payload["reference_number"]) == ("John Doe", "Acme", "INV-42")
    assert payload["intent_detected"] == "billing_inquiry"
    assert payload["disposition"] == "completed"
    assert payload["ai_summary"] == "Caller asked about billing."
    assert payload["action_items"] == ["Send invoice copy"]
    assert payload["transcripts"] == bridge.transcripts
    assert_valid_ingest(payload)


async def test_unknown_intent_recorded_as_other():
    bridge = FakeBridge()
    session, reader, _ = build(bridge)
    task = asyncio.create_task(session.run())
    bridge.tool("collect_caller_info", caller_name="Ann", intent="world_domination")
    await asyncio.sleep(0.05)
    hang_up(reader)
    assert (await asyncio.wait_for(task, 3))["intent_detected"] == "other"


async def test_voicemail_then_end_call():
    bridge = FakeBridge()
    session, _reader, writer = build(bridge)
    task = asyncio.create_task(session.run())
    bridge.tool("leave_voicemail_note", message="Please call me about my order", callback_number="+1555 0002")
    bridge.tool("end_call", reason="done")
    payload = await asyncio.wait_for(task, 3)
    assert payload["disposition"] == "voicemail"
    assert payload["voicemail_message"] == "Please call me about my order"
    assert payload["callback_number"] == "+1555 0002"
    assert writer.closed
    assert_valid_ingest(payload)


async def test_end_call_hangs_up_without_caller_hangup():
    bridge = FakeBridge()
    bridge.transcripts = [{"speaker": "caller", "text": "That's all, thanks", "timestamp_ms": 10}]
    session, _reader, writer = build(bridge)
    task = asyncio.create_task(session.run())
    bridge.tool("end_call")
    payload = await asyncio.wait_for(task, 3)
    assert payload["disposition"] == "completed"
    assert writer.closed


async def test_warm_transfer_redirects_with_whisper():
    bridge = FakeBridge()
    transferer = FakeTransferer(ok=True)
    session, _reader, _ = build(bridge, transferer=transferer)
    task = asyncio.create_task(session.run())
    bridge.tool("collect_caller_info", caller_name="John Doe", caller_company="Acme", intent="billing_inquiry")
    bridge.tool("request_warm_transfer", department="billing", reason="Disputed invoice")
    payload = await asyncio.wait_for(task, 3)
    (_, whisper_text), = transferer.whispers
    assert "John Doe" in whisper_text and "Acme" in whisper_text and "Disputed invoice" in whisper_text
    assert transferer.redirects == [(CHANNEL, "1001", f"ai-whisper/{UUID}")]
    assert ("request_warm_transfer", {"transferring": True}) in [(n, {k: v for k, v in r.items() if k == "transferring"}) for n, r in bridge.tool_results]
    assert payload["disposition"] == "transferred"
    assert payload["transferred_to_extension"] == "1001"
    assert payload["transfer_warm"] is True
    assert_valid_ingest(payload)


async def test_failed_transfer_lets_ai_recover():
    bridge = FakeBridge()
    bridge.transcripts = [{"speaker": "caller", "text": "Billing please", "timestamp_ms": 10}]
    session, _reader, _ = build(bridge, transferer=FakeTransferer(ok=False))
    task = asyncio.create_task(session.run())
    bridge.tool("request_warm_transfer", department="billing")
    await asyncio.sleep(0.2)
    assert not task.done(), "a failed transfer must not drop the caller"
    assert bridge.notes and "message" in bridge.notes[0].lower()
    bridge.tool("end_call")
    payload = await asyncio.wait_for(task, 3)
    assert payload["disposition"] == "completed"
    assert payload["transferred_to_extension"] is None


async def test_transfer_to_unknown_department_rejected():
    bridge = FakeBridge()
    transferer = FakeTransferer()
    session, reader, _ = build(bridge, transferer=transferer)
    task = asyncio.create_task(session.run())
    bridge.tool("request_warm_transfer", department="hr")
    await asyncio.sleep(0.05)
    hang_up(reader)
    await asyncio.wait_for(task, 3)
    name, result = bridge.tool_results[0]
    assert name == "request_warm_transfer" and result["transferring"] is False
    assert transferer.redirects == []


async def test_gemini_unavailable_falls_back_to_operator():
    transferer = FakeTransferer(ok=True)
    session, _reader, _ = build(FakeBridge(fail_connect=True), transferer=transferer)
    payload = await asyncio.wait_for(session.run(), 3)
    assert transferer.redirects == [(CHANNEL, "100", None)]
    assert payload["disposition"] == "transferred"
    assert payload["transferred_to_extension"] == "100"
    assert payload["transfer_warm"] is False


async def test_bridge_dying_mid_call_falls_back_to_operator():
    bridge = FakeBridge()
    transferer = FakeTransferer(ok=True)
    session, _reader, _ = build(bridge, transferer=transferer)
    task = asyncio.create_task(session.run())
    await asyncio.sleep(0.02)
    await bridge.close()
    payload = await asyncio.wait_for(task, 3)
    assert transferer.redirects == [(CHANNEL, "100", None)]
    assert payload["disposition"] == "transferred"


async def test_failed_ingest_is_dead_lettered(tmp_path):
    session, reader, _ = build(backend=FakeBackend(ingest_ok=False), dead_letter_dir=tmp_path)
    hang_up(reader)
    payload = await asyncio.wait_for(session.run(), 3)
    saved = json.loads((tmp_path / f"{UUID}.json").read_text())
    assert saved["tenant_id"] == 7 and saved["payload"] == payload


@pytest.mark.parametrize("caller_id", ["", "unknown"])
async def test_missing_caller_id_recorded_as_unknown(caller_id):
    session, reader, _ = build()
    session.ctx.caller_id = caller_id
    hang_up(reader)
    assert (await asyncio.wait_for(session.run(), 3))["caller_id"] == "unknown"
