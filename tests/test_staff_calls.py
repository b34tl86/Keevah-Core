"""Staff calling in from their extension: greeted by name, and dialling an outside number after their PIN."""
import asyncio
import logging
from datetime import datetime

import pytest

from telephony import call_session
from telephony.call_session import CallContext, CallSession
from telephony.gemini_audio_bridge import ToolCall, build_system_instruction, build_tools
from telephony.staff_calls import find_contact, recognise
from tests.test_call_session import (
    CHANNEL,
    FAST,
    UUID,
    FakeBackend,
    FakeBridge,
    FakeConsults,
    FakeTransferer,
    assert_valid_ingest,
    hang_up,
    link,
    press,
    summarizer,
    until,
)
from tests.test_server import CONFIG, build_service

JOHN = {"name": "John Smith", "extension": "1023", "department": "billing"}
SAM = {"name": "Sam Lee", "extension": "1023", "department": None}
BAYUT = {"name": "Bayut", "number": "+97142345678"}


def tool_names(tools):
    return [d["name"] for d in tools[0]["function_declarations"]]


def dial_tool(tools):
    return next(d for d in tools[0]["function_declarations"] if d["name"] == "dial_out")


# ------------------------------------------------------------------ who is calling


def test_staff_are_recognised_by_their_extension_exactly():
    assert recognise([JOHN, SAM], "1023") == [JOHN, SAM]
    assert recognise([JOHN], " 1023 ") == [JOHN]
    assert recognise([JOHN], "10234") == [] and recognise([JOHN], "+971501023") == []
    assert recognise([JOHN], "") == [] and recognise([JOHN], None) == [] and recognise(None, "1023") == []
    assert find_contact([BAYUT], "  bayut ") == BAYUT and find_contact([BAYUT], "Emaar") is None


def test_a_colleague_is_greeted_by_first_name_and_told_dialling_out_is_off():
    text = build_system_instruction("Be kind.", "Acme", {}, caller_number="1023", caller_staff=[JOHN])
    assert "extension 1023, which belongs to John Smith (billing) on Acme's staff list" in text
    assert 'greet them by first name ("Hi John")' in text
    assert "Caller ID can be wrong" in text
    assert "You can't dial outside numbers on this line" in text
    assert "dial_out" not in tool_names(build_tools({}, caller_staff=[JOHN]))


def test_a_shared_extension_asks_who_it_is():
    text = build_system_instruction("Be kind.", "Acme", {}, caller_number="1023", caller_staff=[JOHN, SAM],
                                    dial_out=True)
    assert "John Smith (billing) and Sam Lee" in text and "ask which of them it is" in text
    assert "pass their name as `staff`" in text
    tool = dial_tool(build_tools({}, caller_staff=[JOHN, SAM], dial_out=True, contacts=[BAYUT]))
    assert tool["parameters"]["properties"]["staff"]["enum"] == ["John Smith", "Sam Lee"]
    assert tool["parameters"]["properties"]["contact"]["enum"] == ["Bayut"]


def test_dialling_out_is_explained_and_the_pin_is_never_asked_aloud():
    text = build_system_instruction("Be kind.", "Acme", {}, caller_number="1023", caller_staff=[JOHN], dial_out=True)
    assert "call `dial_out`" in text and "Don't ask for their PIN yourself" in text
    tool = dial_tool(build_tools({}, caller_staff=[JOHN], dial_out=True))
    assert set(tool["parameters"]["properties"]) == {"number", "name"}


def test_an_ordinary_caller_hears_nothing_about_staff():
    text = build_system_instruction("Be kind.", "Acme", {}, caller_number="+971501234567")
    assert "colleague" not in text and "dial_out" not in text


def test_only_staff_are_offered_dialling_out_at_any_hour():
    from telephony.hours import DAYS

    config = {**CONFIG, "staff_directory": [JOHN], "dial_out_enabled": True, "contacts": [BAYUT]}
    outsider = build_service().bridge_factory({**config, "caller_number": "+971509999999"})
    assert "dial_out" not in tool_names(outsider.tools) and "Hi John" not in outsider.system_instruction
    closed = {**config, "caller_number": "1023", "time_zone": "UTC", "opening_hours": {d: [] for d in DAYS}}
    staff = build_service().bridge_factory(closed)
    assert "dial_out" in tool_names(staff.tools) and "Hi John" in staff.system_instruction
    off = build_service().bridge_factory({**config, "caller_number": "1023", "dial_out_enabled": False})
    assert "dial_out" not in tool_names(off.tools) and "Hi John" in off.system_instruction


# ------------------------------------------------------------------ dialling out on a call


class DialBackend(FakeBackend):
    """Plays the backend's /internal/dial-out: the right PIN is 2580."""

    def __init__(self, answers=None):
        super().__init__()
        self.requests = []
        self.answers = list(answers or [])

    async def dial_out(self, request):
        self.requests.append(request)
        if self.answers:
            return self.answers.pop(0)
        if request["pin"] != "2580":
            return {"ok": False, "reason": "wrong_pin"}
        return {"ok": True, "dial": "9" + "0" + request["number"].removeprefix("+971"), "number": request["number"],
                "contact": request.get("name") or "Bayut"}


def build(caller_id="1023", backend=None, transferer=None, **config):
    ctx = CallContext(
        call_uuid=UUID, tenant_id=7, caller_id=caller_id, channel=CHANNEL, trunk="acme-pbx",
        config={"tenant_name": "Acme", "ai_persona_prompt": "Be kind.", "ai_fallback_extension": "100", "press_zero_enabled": True,
                "department_extensions": {"billing": "1001"}, "staff_directory": [JOHN],
                "dial_out_enabled": True, "outside_line_prefix": "9", "contacts": [BAYUT], **config},
        started_at=datetime(2026, 11, 5, 10, 0, 0),
    )
    reader = asyncio.StreamReader()
    bridge = FakeBridge()
    session = CallSession(ctx, bridge, reader, _Writer(), backend or DialBackend(), None, summarizer, timing=FAST,
                          consults=FakeConsults())
    transferer = transferer or FakeTransferer()
    link(session, reader, transferer)
    return session, reader, bridge, transferer


class _Writer:
    def write(self, chunk):
        pass

    async def drain(self):
        pass

    def close(self):
        pass

    async def wait_closed(self):
        pass


def key_in(reader, keys: str):
    for key in keys:
        press(reader, key.encode())


def ask_dial_out(bridge, **args):
    """The AI calls dial_out (FakeBridge.tool can't take an argument called name)."""
    bridge.tool_calls.put_nowait(ToolCall(id="id-dial_out", name="dial_out", args=args))


def dial_result(bridge):
    return next(r for n, r in bridge.tool_results if n == "dial_out")


async def test_a_right_pin_dials_the_number_and_records_it(caplog):
    caplog.set_level(logging.DEBUG)
    backend = DialBackend()
    session, reader, bridge, transferer = build(backend=backend)
    task = asyncio.create_task(session.run())
    ask_dial_out(bridge, number="050 123 4567", name="Ahmed at Emaar")
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    assert "key in their dial-out PIN" in dial_result(bridge)["instructions"]
    key_in(reader, "2580#")  # the 0 is part of the PIN, not "a person"
    payload = await asyncio.wait_for(task, 3)

    assert backend.requests == [{"tenant_id": 7, "call_uuid": UUID, "staff": "John Smith", "pin": "2580",
                                 "number": "+971501234567", "name": "Ahmed at Emaar"}]
    assert transferer.cold_calls == [(CHANNEL, "90501234567")] and transferer.redirects == []
    assert payload["transfer_attempts"] == [{"department": None, "person": "John Smith", "dialled": "+971501234567",
                                             "contact": "Ahmed at Emaar", "style": "cold", "outcome": "put_through",
                                             "notes_due": False}]
    assert payload["end_reason"] == "transferred"
    assert_valid_ingest(payload)
    assert "2580" not in caplog.text


async def test_dialling_out_rings_whatever_the_waiting_audio(caplog):
    """Issue #30: an outside number sounds like an outgoing call: ringing (AI_MOH_CLASS empty), never the waiting
    audio's music."""
    waiting = {"default": {"source": "music", "track": "calm-piano", "moh": "keevah-7"}, "departments": {}}
    session, reader, bridge, transferer = build(waiting_audio=waiting)
    task = asyncio.create_task(session.run())
    ask_dial_out(bridge, number="050 123 4567", name="Ahmed at Emaar")
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    key_in(reader, "2580#")
    await asyncio.wait_for(task, 3)
    assert transferer.moh == [("cold", "90501234567", "")]


async def test_a_saved_contact_is_dialled_by_name():
    backend = DialBackend()
    session, reader, bridge, transferer = build(backend=backend)
    task = asyncio.create_task(session.run())
    bridge.tool("dial_out", contact="bayut")
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    key_in(reader, "2580#")
    await asyncio.wait_for(task, 3)
    assert backend.requests[0]["number"] == "+97142345678" and backend.requests[0]["name"] is None
    assert transferer.cold_calls == [(CHANNEL, "9042345678")]


async def test_two_wrong_pins_end_dialling_out_for_the_call():
    backend = DialBackend()
    session, reader, bridge, transferer = build(backend=backend)
    task = asyncio.create_task(session.run())
    bridge.tool("dial_out", number="0501234567")
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    key_in(reader, "1111#")
    await until(lambda: any("wasn't right" in n for n in bridge.notes))
    key_in(reader, "2222#")
    await until(lambda: any("wrong again" in n for n in bridge.notes))
    bridge.tool("dial_out", number="0501234567")  # asking again on the same call
    await until(lambda: sum(n == "dial_out" for n, _ in bridge.tool_results) == 2)
    assert "wrong twice" in bridge.tool_results[-1][1]["instructions"]
    hang_up(reader)
    await asyncio.wait_for(task, 3)
    assert [r["pin"] for r in backend.requests] == ["1111", "2222"] and transferer.cold_calls == []


async def test_star_starts_the_pin_again():
    backend = DialBackend()
    session, reader, bridge, _ = build(backend=backend)
    task = asyncio.create_task(session.run())
    bridge.tool("dial_out", number="0501234567")
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    key_in(reader, "99*2580#")
    await asyncio.wait_for(task, 3)
    assert backend.requests[0]["pin"] == "2580"


@pytest.mark.parametrize(("number", "words"), [("+44 20 7946 0958", "isn't a UAE mobile or landline"),
                                               ("0900 123 456", "isn't a UAE mobile or landline"),
                                               ("", "Ask them for the number")])
async def test_a_number_that_cant_be_dialled_is_refused_before_any_pin(number, words):
    backend = DialBackend()
    session, reader, bridge, _ = build(backend=backend)
    task = asyncio.create_task(session.run())
    bridge.tool("dial_out", number=number)
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    assert words in dial_result(bridge)["instructions"]
    hang_up(reader)
    await asyncio.wait_for(task, 3)
    assert backend.requests == []


@pytest.mark.parametrize(("caller_id", "config"), [("+971509999999", {}), ("1023", {"dial_out_enabled": False})])
async def test_nobody_else_can_dial_out(caller_id, config):
    backend = DialBackend()
    session, reader, bridge, transferer = build(caller_id=caller_id, backend=backend, **config)
    task = asyncio.create_task(session.run())
    bridge.tool("dial_out", number="0501234567")
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    assert "isn't available" in dial_result(bridge)["instructions"]
    hang_up(reader)
    await asyncio.wait_for(task, 3)
    assert backend.requests == [] and transferer.cold_calls == []


async def test_a_shared_extension_must_say_who_is_calling():
    backend = DialBackend()
    session, reader, bridge, _ = build(backend=backend, staff_directory=[JOHN, SAM])
    task = asyncio.create_task(session.run())
    bridge.tool("dial_out", number="0501234567")
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    assert "John Smith or Sam Lee" in dial_result(bridge)["instructions"]
    bridge.tool("dial_out", number="0501234567", staff="Sam Lee")
    await until(lambda: sum(n == "dial_out" for n, _ in bridge.tool_results) == 2)
    key_in(reader, "2580#")
    await asyncio.wait_for(task, 3)
    assert backend.requests[0]["staff"] == "Sam Lee"


async def test_no_keys_in_time_dials_nothing(monkeypatch):
    monkeypatch.setattr(call_session, "PIN_WAIT_SECONDS", 0.1)
    backend = DialBackend()
    session, reader, bridge, _ = build(backend=backend)
    task = asyncio.create_task(session.run())
    bridge.tool("dial_out", number="0501234567")
    await until(lambda: any("no PIN was keyed in" in n for n in bridge.notes))
    # Keys after the PIN question has ended work as before: 0 reaches a person.
    press(reader, b"0")
    payload = await asyncio.wait_for(task, 3)
    assert backend.requests == [] and payload["end_reason"] == "caller_pressed_0"


@pytest.mark.parametrize(("reason", "words"), [("locked", "locked for an hour"), ("no_pin", "don't have a dial-out PIN"),
                                               ("off", "isn't switched on")])
async def test_the_backends_refusal_is_explained(reason, words):
    backend = DialBackend(answers=[{"ok": False, "reason": reason}])
    session, reader, bridge, transferer = build(backend=backend)
    task = asyncio.create_task(session.run())
    bridge.tool("dial_out", number="0501234567")
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    key_in(reader, "2580#")
    await until(lambda: any(words in n for n in bridge.notes))
    hang_up(reader)
    await asyncio.wait_for(task, 3)
    assert transferer.cold_calls == []


# ------------------------------------------------------------------ starting a meeting by phone (#57)


def test_a_caller_who_is_not_staff_is_never_offered_the_tool():
    config = {**CONFIG, "staff_directory": [JOHN], "meetings_enabled": True, "dial_out_enabled": True}
    outsider = build_service().bridge_factory({**config, "caller_number": "+971509999999"})
    assert "start_meeting" not in tool_names(outsider.tools) and "start_meeting" not in outsider.system_instruction
    staff = build_service().bridge_factory({**config, "caller_number": "1023"})
    assert "start_meeting" in tool_names(staff.tools) and "Call `start_meeting`" in staff.system_instruction
    off = build_service().bridge_factory({**config, "caller_number": "1023", "meetings_enabled": False})
    assert "start_meeting" not in tool_names(off.tools) and "start_meeting" not in off.system_instruction


def test_the_meeting_tool_takes_people_and_notes_and_never_a_pin():
    tools = build_tools({}, caller_staff=[JOHN], meetings=True)
    tool = next(d for d in tools[0]["function_declarations"] if d["name"] == "start_meeting")
    assert set(tool["parameters"]["properties"]) == {"people", "notes"}
    assert tool["parameters"]["properties"]["people"]["type"] == "array"
    from google.genai import types

    types.Tool.model_validate(tools[0])  # a declaration Gemini takes
    shared = next(d for d in build_tools({}, caller_staff=[JOHN, SAM], meetings=True)[0]["function_declarations"]
                  if d["name"] == "start_meeting")
    assert shared["parameters"]["properties"]["staff"]["enum"] == ["John Smith", "Sam Lee"]
    text = build_system_instruction("Be kind.", "Acme", {}, caller_number="1023", caller_staff=[JOHN], meetings=True)
    assert "Call `start_meeting`" in text and "never hear it" in text
    # Without meetings the instruction is exactly what it was.
    assert build_system_instruction("Be kind.", "Acme", {}, caller_number="1023", caller_staff=[JOHN]) == \
        build_system_instruction("Be kind.", "Acme", {}, caller_number="1023", caller_staff=[JOHN], meetings=False)


RESOLVE_CONFIG = {
    "staff_directory": [JOHN, {"name": "Ahmed Hassan", "extension": "1031"}, {"name": "Ahmed Ali", "extension": "1033"},
                        {"name": "Sara Khan", "extension": "1032"}, {"name": "No Phone", "extension": ""},
                        {"name": "Odd Phone", "extension": "10,31"}],
    "department_extensions": {"customer_service": "2000", "billing": "1001"},
    "contacts": [BAYUT], "outside_line_prefix": "9",
}


@pytest.mark.parametrize(("spoken", "expected"), [
    ("Sara Khan", ("staff", "1032", "Sara Khan", None)),
    ("  sara  ", ("staff", "1032", "Sara Khan", None)),  # a first name only one person has
    ("ahmed hassan", ("staff", "1031", "Ahmed Hassan", None)),
    ("1031", ("staff", "1031", "Ahmed Hassan", None)),
    ("extension 1032", ("staff", "1032", "Sara Khan", None)),
    ("Customer Service", ("department", "2000", "customer service", None)),
    ("customer_service", ("department", "2000", "customer service", None)),
    ("1001", ("department", "1001", "billing", None)),
    ("050 123 4567", ("outside", "90501234567", "050 123 4567", "+971501234567")),
    ("+971 4 234 5678", ("outside", "9042345678", "04 234 5678", "+97142345678")),
    ("bayut", ("outside", "9042345678", "Bayut", "+97142345678")),
])
def test_spoken_people_are_resolved_to_who_to_ring(spoken, expected):
    from telephony.staff_calls import resolve_target

    target = resolve_target(RESOLVE_CONFIG, spoken)
    assert (target.kind, target.dial, target.label, target.number) == expected


@pytest.mark.parametrize("spoken", [
    "Ahmed",  # two Ahmeds: ask which
    "Zorro", "", "   ", None, "No Phone", "Odd Phone",
    "5555",  # no such extension, and not a UAE number
    "+44 20 7946 0958", "0900 123 456", "800 1234",  # international, premium and free-phone numbers
    "0501234567,9999", "0501234567&Dial(PJSIP/evil)", "*99#", "1031;Dial(x)", "1031@evil",  # never a dialplan string
])
def test_anything_else_is_nobody(spoken):
    from telephony.staff_calls import resolve_target

    assert resolve_target(RESOLVE_CONFIG, spoken) is None


# Only an exact caller ID may start a meeting (review I1): the extension itself, or it after a known prefix. A longer
# number that merely ends in an extension's digits, or a caller ID name, greets them as a colleague and no more.
LOOSE = [
    ("+97142341023", "", {"staff_extension_length": 4}),  # last digits
    ("+971509999999", "John Smith", {"staff_match_caller_name": True}),  # caller ID name only
]


@pytest.mark.parametrize(("number", "name", "rules"), LOOSE)
def test_a_caller_recognised_only_loosely_is_never_offered_the_tool(number, name, rules):
    config = {**CONFIG, "staff_directory": [JOHN], "meetings_enabled": True, **rules}
    bridge = build_service().bridge_factory({**config, "caller_number": number, "caller_name": name})
    assert "Hi John" in bridge.system_instruction  # still greeted as a colleague
    assert "start_meeting" not in tool_names(bridge.tools) and "start_meeting" not in bridge.system_instruction


def test_an_exact_or_prefixed_extension_is_offered_the_tool():
    config = {**CONFIG, "staff_directory": [JOHN], "meetings_enabled": True, "staff_strip_prefixes": ["9714234"]}
    for number in ("1023", "97142341023"):
        bridge = build_service().bridge_factory({**config, "caller_number": number})
        assert "start_meeting" in tool_names(bridge.tools)
