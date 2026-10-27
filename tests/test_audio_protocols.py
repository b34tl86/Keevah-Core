import asyncio
import struct
import tracemalloc
import uuid

import numpy as np
import pytest

from telephony import fastagi
from telephony.audio import (
    FRAME_BYTES,
    Resampler,
    resample_8k_to_16k,
    resample_24k_to_8k,
)
from telephony.audiosocket import (
    KIND_AUDIO,
    KIND_HANGUP,
    KIND_UUID,
    encode_frame,
    parse_uuid,
    read_frame,
)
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


def _tone(freq: float, rate: int, secs: float = 0.5, amp: int = 8000) -> bytes:
    n = np.arange(int(rate * secs))
    return (amp * np.sin(2 * np.pi * freq * n / rate)).astype("<i2").tobytes()


def _convert_in_20ms_chunks(src: int, dst: int, pcm: bytes) -> np.ndarray:
    r, step = Resampler(src, dst), src * 2 // 50
    out = b"".join(r.convert(pcm[i:i + step]) for i in range(0, len(pcm), step))
    return np.frombuffer(out, "<i2")[dst // 20:].astype(np.float64)  # skip 50 ms of filter warm-up


def _level_db(src: int, dst: int, freq: float) -> float:
    out = _convert_in_20ms_chunks(src, dst, _tone(freq, src))
    return 20 * np.log10(max(np.sqrt(np.mean(out**2)), 1e-3) / (8000 / np.sqrt(2)))


RATE_PAIRS = [(24000, 8000), (48000, 8000), (44100, 8000), (8000, 16000), (8000, 48000), (8000, 44100)]


@pytest.mark.parametrize(("src", "dst"), RATE_PAIRS)
def test_resampler_keeps_the_speech_band(src, dst):
    for freq in (300, 1000, 3000):
        assert abs(_level_db(src, dst, freq)) < 0.5, freq


@pytest.mark.parametrize(("src", "dst", "freq"), [(24000, 8000, 5000), (24000, 8000, 9000), (48000, 8000, 6000),
                                                  (48000, 8000, 15000), (44100, 8000, 7000)])
def test_downsampling_removes_sound_the_new_rate_cannot_carry(src, dst, freq):
    # Without a low-pass filter these fold back into the speech band as a harsh, buzzy edge on the voice.
    assert _level_db(src, dst, freq) < -60


@pytest.mark.parametrize(("src", "dst"), [(8000, 16000), (8000, 48000)])
def test_upsampling_adds_no_mirror_images_above_the_original_band(src, dst):
    out = _convert_in_20ms_chunks(src, dst, _tone(1000, src))
    spectrum = np.abs(np.fft.rfft(out * np.hanning(len(out)))) ** 2
    freqs = np.fft.rfftfreq(len(out), 1 / dst)
    above = spectrum[freqs > src / 2 * 1.1].sum() / spectrum.sum()
    assert 10 * np.log10(above + 1e-20) < -60


def test_resampler_output_does_not_depend_on_how_the_input_is_chunked():
    pcm = _tone(1234, 24000, 0.3)
    expected = Resampler(24000, 8000).convert(pcm)
    r, out, i = Resampler(24000, 8000), [], 0
    for size in [7, 960, 1, 333, 2, 4801, 5] * 100:  # odd sizes split samples across chunks
        if i >= len(pcm):
            break
        out.append(r.convert(pcm[i:i + size]))
        i += size
    assert b"".join(out) == expected


def test_converting_a_long_announcement_in_one_go_uses_little_memory():
    # A recorded announcement (the AI notice) is converted in one call; building every output's filter window at once
    # would briefly need hundreds of MB for a few seconds of speech.
    pcm = _tone(440, 24000, secs=10.0)
    tracemalloc.start()
    try:
        Resampler(24000, 8000).convert(pcm)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 40_000_000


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


async def _agi_exchange(register, env_lines, call_ended=None, *, get_variable: str | None = "200 result=0",
                        **handlers):
    """Play Asterisk: send the AGI environment, answer each command, return the commands. `get_variable` is the
    answer to GET VARIABLE ("200 result=0" when the variable isn't set; None: never answer it). `handlers`: the
    consult and consult_result answers."""
    server = await serve_fastagi("127.0.0.1", 0, register, call_ended=call_ended, **handlers)
    port = server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(("\n".join(env_lines) + "\n\n").encode())
    await writer.drain()
    commands = []
    while line := await asyncio.wait_for(reader.readline(), 2):
        commands.append(line.decode().strip())
        reply = get_variable if commands[-1].startswith("GET VARIABLE") else "200 result=1"
        if reply is not None:
            writer.write(f"{reply}\n".encode())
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
    assert commands == ["GET VARIABLE KEEVAH_TEST", 'SET VARIABLE CALL_UUID "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"']


async def test_fastagi_refuses_unsafe_variable_values():
    async def register(env):
        return {"CALL_UUID": 'x"\nEXEC Dial PJSIP/evil'}

    assert await _agi_exchange(register, ["agi_arg_1: 7"]) == ["GET VARIABLE KEEVAH_TEST"]


async def test_fastagi_refuses_a_value_or_name_ending_in_a_new_line():
    # Python's "$" also matches before a final new line, which would end the SET VARIABLE command early.
    async def register(env):
        return {"FALLBACK_EXT": "100\n", "CALL_UUID\n": "x"}

    assert await _agi_exchange(register, ["agi_arg_1: 7"]) == ["GET VARIABLE KEEVAH_TEST"]


async def test_fastagi_answers_a_health_check_without_registering_a_call():
    # The dashboard's System page asks this; it must not create a call or log a bogus error.
    calls = []

    async def register(env):
        calls.append(env)
        return {"CALL_UUID": "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"}

    commands = await _agi_exchange(register, ["agi_network: yes", "agi_request: agi://127.0.0.1:4573/health"])
    assert commands == ['SET VARIABLE KEEVAH_HEALTH "ok"']
    assert calls == []


async def test_fastagi_tells_the_dialplan_how_a_call_ended_without_registering_a_call():
    registered, asked = [], []

    async def register(env):
        registered.append(env)
        return {"CALL_UUID": "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"}

    async def call_ended(env):
        asked.append(env["agi_arg_1"])
        return {"KEEVAH_END": "hangup"}

    commands = await _agi_exchange(register, ["agi_request: agi://127.0.0.1:4573/ended",
                                              "agi_arg_1: 4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"], call_ended)
    assert commands == ['SET VARIABLE KEEVAH_END "hangup"']
    assert asked == ["4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"] and registered == []


async def test_fastagi_ended_query_that_fails_sets_nothing_so_the_caller_reaches_a_person():
    async def register(env):
        raise AssertionError("not a registration")

    async def call_ended(env):
        raise RuntimeError("bug")

    assert await _agi_exchange(register, ["agi_request: agi://127.0.0.1:4573/ended", "agi_arg_1: x"], call_ended) == []


async def test_fastagi_register_failure_sets_nothing():
    async def register(env):
        raise RuntimeError("backend down")

    assert await _agi_exchange(register, ["agi_arg_1: 7"]) == ["GET VARIABLE KEEVAH_TEST"]


CALL = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"
TEST_TOKEN = "q3Jz8x-Tn_4bYw2LkPa9sVd0eRf7GhUc1MiNo5Xy6Zt"


async def test_fastagi_reads_keevah_test_variable():
    """A test call carries a one-off token in KEEVAH_TEST (set by Keevah's Originate); registration gets it."""
    seen = []

    async def register(env):
        seen.append(dict(env))
        return {"CALL_UUID": CALL}

    commands = await _agi_exchange(register, ["agi_arg_1: 7"], get_variable=f"200 result=1 ({TEST_TOKEN})")
    assert commands == ["GET VARIABLE KEEVAH_TEST", f'SET VARIABLE CALL_UUID "{CALL}"']
    assert seen[-1]["keevah_test"] == TEST_TOKEN

    # An ordinary call: the variable isn't set, and nothing else can pose as it.
    commands = await _agi_exchange(register, ["agi_arg_1: 7", "keevah_test: forged"], get_variable="200 result=0")
    assert commands == ["GET VARIABLE KEEVAH_TEST", f'SET VARIABLE CALL_UUID "{CALL}"']
    assert "keevah_test" not in seen[-1]


@pytest.mark.parametrize("reply", [
    "510 Invalid or unknown command",
    "511 Command Not Permitted on a dead channel",
    "HANGUP",
    "200 result=1",
    "200 result=1 ()",
    '200 result=1 (tok"en; EXEC Dial PJSIP/evil)',
    f"200 result=1 ({'x' * 300})",
    None,  # never answered
])
async def test_fastagi_get_variable_failure_registers_normally(reply, monkeypatch):
    monkeypatch.setattr(fastagi, "READ_TIMEOUT", 0.2)
    seen = []

    async def register(env):
        seen.append(dict(env))
        return {"CALL_UUID": CALL}

    commands = await _agi_exchange(register, ["agi_arg_1: 7"], get_variable=reply)
    assert commands == ["GET VARIABLE KEEVAH_TEST", f'SET VARIABLE CALL_UUID "{CALL}"']
    assert len(seen) == 1 and "keevah_test" not in seen[0]


async def test_fastagi_registration_that_crashes_hangs_up_a_test_call():
    async def register(env):
        raise RuntimeError("bug")

    commands = await _agi_exchange(register, ["agi_arg_1: 7"], get_variable=f"200 result=1 ({TEST_TOKEN})")
    assert commands == ["GET VARIABLE KEEVAH_TEST", "HANGUP"]  # not the dialplan fallback
    assert await _agi_exchange(register, ["agi_arg_1: 7"]) == ["GET VARIABLE KEEVAH_TEST"]  # ordinary: fallback


async def test_fastagi_hangs_up_instead_of_setting_variables():
    async def register(env):
        return {"_hangup": "1", "CALL_UUID": CALL}

    commands = await _agi_exchange(register, ["agi_arg_1: 7"], get_variable=f"200 result=1 ({TEST_TOKEN})")
    assert commands == ["GET VARIABLE KEEVAH_TEST", "HANGUP"]


async def test_fastagi_consult_paths_set_variables():
    """The colleague's leg of a warm transfer asks /consult for its AudioSocket UUID, then /consult-result whether to
    Bridge the caller in. Neither is a new call: no KEEVAH_TEST check, nothing registered."""
    registered, asked = [], []

    async def register(env):
        registered.append(env)
        return {"CALL_UUID": CALL}

    async def consult(env):
        asked.append(("consult", env["agi_arg_1"]))
        return {"KEEVAH_CONSULT_UUID": CALL}

    async def consult_result(env):
        asked.append(("result", env["agi_arg_1"]))
        return {"KEEVAH_CONSULT_RESULT": "accept"}

    handlers = {"consult": consult, "consult_result": consult_result}
    consult_id = "Zq3Jz8xTn_4bYw2LkPa9-w"
    commands = await _agi_exchange(register, ["agi_request: agi://127.0.0.1:4573/consult", f"agi_arg_1: {consult_id}"],
                                   **handlers)
    assert commands == [f'SET VARIABLE KEEVAH_CONSULT_UUID "{CALL}"']
    commands = await _agi_exchange(register, ["agi_request: agi://127.0.0.1:4573/consult-result",
                                              f"agi_arg_1: {consult_id}"], **handlers)
    assert commands == ['SET VARIABLE KEEVAH_CONSULT_RESULT "accept"']
    assert asked == [("consult", consult_id), ("result", consult_id)] and registered == []

    # Anything going wrong hangs the colleague's leg up: it is never bridged, and never becomes a call of its own.
    async def broken(env):
        raise RuntimeError("bug")

    for path in ("/consult", "/consult-result"):
        env = [f"agi_request: agi://127.0.0.1:4573{path}", "agi_arg_1: x"]
        assert await _agi_exchange(register, env, consult=broken, consult_result=broken) == ["HANGUP"]
        assert await _agi_exchange(register, env) == ["HANGUP"]  # a service without consults
    assert registered == []
