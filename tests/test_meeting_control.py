"""The dashboard's control port takes several actions (#57): each has its own validator."""
import json

import pytest

from backend.config import settings
from backend.services import telephony_control
from telephony.control import OK_RESULTS, parse_command, serve_control

CALL = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"
SECRET = settings.internal_api_secret
TARGET = {"kind": "staff", "dial": "101", "label": "Sam Lee"}


def raw(action, **fields) -> bytes:
    base = {
        "meeting_add": {"call_uuid": CALL, "by": "Sam  Lee", "user_id": 7, "host_extension": "100", "target": TARGET},
        "meeting_drop": {"call_uuid": CALL, "person_id": "0a1b2c3d", "by": "Sam Lee", "user_id": 7},
        "meeting_end": {"call_uuid": CALL, "by": "Sam Lee"},
    }[action]
    data = {"secret": SECRET, "action": action, **base, **fields}
    return json.dumps({k: v for k, v in data.items() if v is not ...}).encode()


def test_valid_commands_are_read_with_by_collapsed():
    command, error = parse_command(raw("meeting_add"), SECRET)
    assert error is None
    assert command == {"action": "meeting_add", "call_uuid": CALL, "by": "Sam Lee", "user_id": 7,
                       "host_extension": "100", "target": TARGET}
    assert parse_command(raw("meeting_add", host_extension=None), SECRET)[0]["host_extension"] is None
    assert parse_command(raw("meeting_add", host_extension=...), SECRET)[0]["host_extension"] is None
    outside = {"kind": "outside", "dial": "0501234567", "label": "Lee", "number": "+971501234567"}
    assert parse_command(raw("meeting_add", target=outside), SECRET)[0]["target"] == outside
    assert parse_command(raw("meeting_drop"), SECRET)[0] == {
        "action": "meeting_drop", "call_uuid": CALL, "person_id": "0a1b2c3d", "by": "Sam Lee", "user_id": 7}
    assert parse_command(raw("meeting_end"), SECRET)[0] == {"action": "meeting_end", "call_uuid": CALL, "by": "Sam Lee"}


OUTSIDE = {"kind": "outside", "dial": "0501234567", "label": "Lee", "number": "+971501234567"}


@pytest.mark.parametrize(("action", "fields"), [
    ("meeting_add", {"call_uuid": "../etc"}),
    ("meeting_add", {"target": {**TARGET, "dial": "10a"}}),
    ("meeting_add", {"target": {**TARGET, "kind": "pbx"}}),
    ("meeting_add", {"target": {**TARGET, "label": "x" * 81}}),
    ("meeting_add", {"target": {**TARGET, "number": "+971501234567"}}),
    ("meeting_add", {"target": {k: v for k, v in OUTSIDE.items() if k != "number"}}),
    ("meeting_add", {"target": {**OUTSIDE, "number": "0501234567"}}),
    ("meeting_add", {"host_extension": "12a"}),
    ("meeting_add", {"user_id": 0}),
    ("meeting_add", {"user_id": True}),
    ("meeting_add", {"user_id": 1.0}),
    ("meeting_add", {"user_id": "7"}),
    ("meeting_add", {"by": "   "}),
    ("meeting_add", {"by": "x" * 81}),
    ("meeting_drop", {"person_id": "0a1b2c3d4"}),
    ("meeting_drop", {"person_id": "0A1B2C3D"}),
    ("meeting_drop", {"user_id": 0}),
    ("meeting_drop", {"call_uuid": "nope"}),
    ("meeting_end", {"by": ""}),
    ("meeting_end", {"call_uuid": 5}),
])
def test_bad_meeting_commands_are_refused(action, fields):
    assert parse_command(raw(action, **fields), SECRET) == (None, "bad_request")


@pytest.mark.parametrize("action", ["meeting_add", "meeting_drop", "meeting_end"])
def test_a_wrong_secret_is_forbidden(action):
    assert parse_command(raw(action, secret="wrong-secret-0000"), SECRET) == (None, "forbidden")


async def test_serve_control_dispatches_by_action(monkeypatch):
    seen = {}

    def handler(word):
        async def run(command):
            seen[command["action"]] = command
            return word
        return run

    server = await serve_control(0, SECRET, {"meeting_add": handler("added"), "meeting_drop": handler("no_such")})
    monkeypatch.setattr(settings, "telephony_control_port", server.sockets[0].getsockname()[1])

    async def ask(line: bytes) -> dict:
        import asyncio
        reader, writer = await asyncio.open_connection("127.0.0.1", settings.telephony_control_port)
        writer.write(line + b"\n")
        await writer.drain()
        answer = json.loads(await reader.readline())
        writer.close()
        return answer

    try:
        assert await ask(raw("meeting_add")) == {"ok": True, "result": "added"}
        assert await ask(raw("meeting_drop")) == {"ok": False, "result": "no_such"}
        assert await ask(raw("meeting_end")) == {"ok": False, "result": "bad_request"}
    finally:
        server.close()
        await server.wait_closed()
    assert seen["meeting_add"]["target"] == TARGET and set(seen) == {"meeting_add", "meeting_drop"}
    assert OK_RESULTS == {"put_through", "added", "dropped", "ended"}


async def test_meeting_add_round_trip(monkeypatch):
    seen = []

    async def add(command):
        seen.append(command)
        return "added"

    async def drop(command):
        return "dropped"

    async def end(command):
        return "ended"

    server = await serve_control(0, SECRET, {"meeting_add": add, "meeting_drop": drop, "meeting_end": end})
    monkeypatch.setattr(settings, "telephony_control_port", server.sockets[0].getsockname()[1])
    try:
        assert await telephony_control.meeting_add(
            CALL, by="Sam Lee", user_id=7, host_extension=None, target=TARGET, ring_seconds=20) == "added"
        assert await telephony_control.meeting_drop(CALL, "0a1b2c3d", by="Sam", user_id=7) == "dropped"
        assert await telephony_control.meeting_end(CALL, by="Sam") == "ended"
    finally:
        server.close()
        await server.wait_closed()
    assert seen[0]["target"]["dial"] == "101" and seen[0]["host_extension"] is None


async def test_the_waits(monkeypatch):
    waits = []

    async def fake_send(command, *, wait_seconds):
        waits.append(wait_seconds)
        return "x"

    monkeypatch.setattr(telephony_control, "send", fake_send)
    await telephony_control.meeting_add(CALL, by="a", user_id=1, host_extension=None, target=TARGET, ring_seconds=25)
    await telephony_control.meeting_drop(CALL, "0a1b2c3d", by="a", user_id=1)
    await telephony_control.meeting_end(CALL, by="a")
    assert waits == [170, 20, 20]
