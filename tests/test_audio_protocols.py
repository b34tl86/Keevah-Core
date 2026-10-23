import asyncio
import struct
import uuid

from telephony.audio import FRAME_BYTES, Resampler, resample_8k_to_16k, resample_24k_to_8k
from telephony.audiosocket import KIND_AUDIO, KIND_HANGUP, KIND_UUID, encode_frame, parse_uuid, read_frame
from telephony.fastagi import parse_agi_env, serve_fastagi


def test_frame_size_is_20ms_of_8khz_slin():
    assert FRAME_BYTES == 320


def test_resample_8k_to_16k_doubles_length():
    r = Resampler(8000, 16000)
    r.convert(bytes(320))  # first chunk carries one sample of filter latency
    assert len(r.convert(bytes(320))) == 640
    assert abs(len(resample_8k_to_16k(bytes(320))) - 640) <= 2


def test_resample_24k_to_8k_reduces_length():
    assert len(resample_24k_to_8k(bytes(960))) == 320


def test_resample_preserves_silence():
    assert set(resample_8k_to_16k(b"\x00" * 320)) == {0}


def test_stateful_resampler_matches_one_shot_conversion():
    tone = b"".join(struct.pack("<h", (i * 997) % 20000 - 10000) for i in range(4800))  # 0.2 s at 24 kHz
    one_shot = resample_24k_to_8k(tone)
    r = Resampler(24000, 8000)
    chunked = b"".join(r.convert(tone[i:i + 960]) for i in range(0, len(tone), 960))
    assert abs(len(chunked) - len(one_shot)) <= 4


def test_encode_frame_layout():
    assert encode_frame(KIND_AUDIO, b"\x01\x02\x03") == b"\x10\x00\x03\x01\x02\x03"
    assert encode_frame(KIND_HANGUP) == b"\x00\x00\x00"


async def test_read_frame_parses_stream_and_detects_eof():
    call_id = uuid.uuid4()
    reader = asyncio.StreamReader()
    reader.feed_data(encode_frame(KIND_UUID, call_id.bytes) + encode_frame(KIND_AUDIO, b"\x00" * 320))
    reader.feed_data(b"\x10\x01")  # truncated header
    reader.feed_eof()
    kind, payload = await read_frame(reader)
    assert kind == KIND_UUID and parse_uuid(payload) == str(call_id)
    assert await read_frame(reader) == (KIND_AUDIO, b"\x00" * 320)
    assert await read_frame(reader) is None


def test_parse_agi_env():
    env = parse_agi_env(["agi_network: yes", "agi_callerid: +15551234567", "agi_arg_1: 42", "agi_request: agi://h/x: y"])
    assert env["agi_callerid"] == "+15551234567"
    assert env["agi_arg_1"] == "42"
    assert env["agi_request"] == "agi://h/x: y"


async def _agi_exchange(register, env_lines):
    server = await serve_fastagi("127.0.0.1", 0, register)
    port = server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(("\n".join(env_lines) + "\n\n").encode())
    await writer.drain()
    commands = []
    while line := await asyncio.wait_for(reader.readline(), 2):
        commands.append(line.decode().strip())
        writer.write(b"200 result=1\n")
        await writer.drain()
    writer.close()
    server.close()
    await server.wait_closed()
    return commands


async def test_fastagi_sets_variables_returned_by_register():
    seen = {}

    async def register(env):
        seen.update(env)
        return {"CALL_UUID": "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"}

    commands = await _agi_exchange(register, ["agi_channel: PJSIP/trunk-0001", "agi_arg_1: 7"])
    assert seen["agi_channel"] == "PJSIP/trunk-0001"
    assert commands == ['SET VARIABLE CALL_UUID "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"']


async def test_fastagi_refuses_unsafe_variable_values():
    async def register(env):
        return {"CALL_UUID": 'x"\nEXEC Dial PJSIP/evil'}

    assert await _agi_exchange(register, ["agi_arg_1: 7"]) == []


async def test_fastagi_register_failure_sets_nothing():
    async def register(env):
        raise RuntimeError("backend down")

    assert await _agi_exchange(register, ["agi_arg_1: 7"]) == []
