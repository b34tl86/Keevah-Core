import asyncio
import uuid

from scripts.mic_call import register_call, stream_call
from telephony.audiosocket import KIND_AUDIO, KIND_HANGUP, KIND_UUID, encode_frame, read_frame
from telephony.fastagi import serve_fastagi

CALL_UUID = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"


async def test_register_call_presents_itself_like_asterisk():
    seen = {}

    async def register(env):
        seen.update(env)
        return {"CALL_UUID": CALL_UUID, "FALLBACK_EXT": "100"}

    server = await serve_fastagi("127.0.0.1", 0, register)
    port = server.sockets[0].getsockname()[1]
    assert await register_call("127.0.0.1", port, tenant_id=3, trunk="mic-test", caller_id="mic-test") == CALL_UUID
    server.close()
    await server.wait_closed()
    assert (seen["agi_arg_1"], seen["agi_arg_2"], seen["agi_callerid"]) == ("3", "mic-test", "mic-test")
    assert seen["agi_channel"]


async def test_register_call_without_a_call_uuid_returns_none():
    async def register(env):
        return {}

    server = await serve_fastagi("127.0.0.1", 0, register)
    port = server.sockets[0].getsockname()[1]
    assert await register_call("127.0.0.1", port, tenant_id=99, trunk="", caller_id="x") is None
    server.close()
    await server.wait_closed()


async def test_stream_call_sends_uuid_and_mic_audio_and_plays_ai_audio():
    received = []

    async def fake_telephony(reader, writer):
        for _ in range(3):  # UUID + two mic frames
            received.append(await read_frame(reader))
        writer.write(encode_frame(KIND_AUDIO, b"\x07\x00" * 160))
        await writer.drain()
        writer.close()  # the AI ended the call

    server = await asyncio.start_server(fake_telephony, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    mic: asyncio.Queue = asyncio.Queue()
    for _ in range(2):
        mic.put_nowait(b"\x01\x00" * 160)
    played = []
    await asyncio.wait_for(stream_call("127.0.0.1", port, CALL_UUID, mic, played.append, asyncio.Event()), 3)
    server.close()
    await server.wait_closed()

    assert received[0] == (KIND_UUID, uuid.UUID(CALL_UUID).bytes)
    assert received[1:] == [(KIND_AUDIO, b"\x01\x00" * 160)] * 2
    assert played == [b"\x07\x00" * 160]


async def test_stream_call_hangs_up_when_asked_to_stop():
    got = []

    async def fake_telephony(reader, writer):
        while (frame := await read_frame(reader)) is not None:
            got.append(frame[0])
            if frame[0] == KIND_HANGUP:
                break
        writer.close()

    server = await asyncio.start_server(fake_telephony, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    stop = asyncio.Event()
    task = asyncio.create_task(stream_call("127.0.0.1", port, CALL_UUID, asyncio.Queue(), lambda pcm: None, stop))
    await asyncio.sleep(0.05)
    stop.set()  # the user pressed Ctrl+C
    await asyncio.wait_for(task, 3)
    server.close()
    await server.wait_closed()
    assert got[0] == KIND_UUID and got[-1] == KIND_HANGUP


# --- Echo guard: laptop speakers feed Keevah's voice back into the built-in mic ---------------

def test_echo_guard_mutes_the_mic_while_keevah_is_audible_and_for_a_short_tail():
    from scripts.mic_call import EchoGuard

    guard = EchoGuard(tail=0.3)
    frame = b"\x01\x02" * 160
    assert guard.filter(frame, now=10.0) == frame  # nothing played yet
    guard.played(True, now=10.0)
    assert guard.filter(frame, now=10.1) == bytes(len(frame))  # Keevah talking: send silence
    guard.played(False, now=10.2)  # output went quiet; the room's echo still lingers
    assert guard.filter(frame, now=10.25) == bytes(len(frame))
    assert guard.filter(frame, now=10.35) == frame  # tail over: the caller is heard again


def test_speakers_are_told_apart_from_headphones_by_device_name():
    from scripts.mic_call import uses_speakers

    assert uses_speakers("MacBook Air Speakers") and uses_speakers("Built-in Output")
    assert not uses_speakers("External Headphones")
    assert not uses_speakers("AirPods Pro")
    assert not uses_speakers("Jabra Evolve2 65")
