"""ConfBridge rooms on Keevah's Asterisk, over AMI (telephony/rooms.py), against the fake AMI."""
import asyncio
import logging
import time
import uuid

import pytest

from backend.services.ami_service import AmiClient
from telephony.rooms import AsteriskRooms, RoomError, RoomMember, room_call_uuid, room_name
from tests.test_ami import FakeAmi

CALL = "5f0c7f0e-2d3a-4a66-9a43-0f2f6f3b1c11"
ROOM = room_name(CALL)
CONSULT = "Zq3Jz8xTn_4bYw2LkPa9-w"
LEG = "9d1a8b3c-0e45-4f6d-8a77-6c2b1d0e9f10"


async def server_with(**kwargs):
    server = FakeAmi(**kwargs)
    server.port = await server.start()
    return server


def rooms_for(server, ring_timeout=25):
    return AsteriskRooms(lambda: AmiClient("127.0.0.1", server.port, "keevah", "ami-pass", timeout=5.0),
                         ring_timeout=ring_timeout)


async def until_seen(server, action):
    deadline = time.monotonic() + 3
    while not any(a["Action"] == action for a in server.actions):
        assert time.monotonic() < deadline, f"{action} never arrived"
        await asyncio.sleep(0.005)


def sent(server, action):
    return [a for a in server.actions if a["Action"] == action]


async def test_ring_in_originates_into_keevah_meeting():
    server = await server_with(delays={"Originate": 0.2})  # a synchronous Originate: it answers once the leg does
    rooms = rooms_for(server)
    assert await rooms.ring_in("acme-pbx", "1001", ROOM, CONSULT, "Sam", channel_id=LEG, ring_timeout=7) is True
    (originate,) = sent(server, "Originate")
    assert originate["Channel"] == "PJSIP/1001@acme-pbx"
    assert (originate["Context"], originate["Exten"], originate["Priority"]) == ("keevah-meeting", "s", "1")
    assert originate["Timeout"] == "7000"
    assert originate["CallerID"] == '"Meeting: Sam"'
    assert originate["Variable"] == f"KEEVAH_CONSULT_ID={CONSULT},KEEVAH_MEETING_ROOM={ROOM}"
    assert originate["ChannelId"] == LEG
    assert "Async" not in originate
    await server.stop()


async def test_ring_in_cleans_the_label_for_the_caller_id_field():
    server = await server_with()
    label = 'Sam "the <boss>"\r\nAction: Hangup' + "x" * 80
    assert await rooms_for(server).ring_in("acme-pbx", "1001", ROOM, CONSULT, label, channel_id=LEG) is True
    caller_id = sent(server, "Originate")[0]["CallerID"]
    assert caller_id.startswith('"Meeting: Sam the boss') and caller_id.endswith('"')
    assert caller_id.count('"') == 2 and not any(c in caller_id for c in "<>\r\n")
    assert len(caller_id) < 60
    assert not sent(server, "Hangup")
    await server.stop()


async def test_ring_in_no_answer_is_false():
    server = await server_with(fail={"Originate"})
    assert await rooms_for(server).ring_in("acme-pbx", "1001", ROOM, CONSULT, "Sam", channel_id=LEG) is False
    await server.stop()


async def test_ring_in_without_the_meeting_context_says_so_once(caplog):
    """Asterisk refuses the Originate when [keevah-meeting] isn't in extensions.conf: nobody rings, and the log says why."""
    server = await server_with(errors={"Originate": "Extension does not exist."})
    rooms = rooms_for(server)
    with caplog.at_level(logging.WARNING, "telephony.rooms"):
        for _ in range(2):
            assert await rooms.ring_in("acme-pbx", "1001", ROOM, CONSULT, "Sam", channel_id=LEG) is False
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "[keevah-meeting]" in warnings[0] and "dialplan reload" in warnings[0]
    await server.stop()


@pytest.mark.parametrize("trunk,dial,room,consult_id,channel_id", [
    ("acme-pbx", "1001", "keevah-a,EVIL=1", CONSULT, LEG),
    ("acme-pbx", "10#01", ROOM, CONSULT, LEG),
    ("acme-pbx", "", ROOM, CONSULT, LEG),
    ("acme pbx", "1001", ROOM, CONSULT, LEG),
    ("acme-pbx", "1001", ROOM, "id,KEEVAH_MEETING_ROOM=x", LEG),
    ("acme-pbx", "1001", ROOM, CONSULT, "")])
async def test_ring_in_refuses_unsafe_values(trunk, dial, room, consult_id, channel_id):
    server = await server_with()
    assert await rooms_for(server).ring_in(trunk, dial, room, consult_id, "Sam", channel_id=channel_id) is False
    assert not sent(server, "Originate")
    await server.stop()


async def test_ring_in_cancelled_hangs_the_leg_up():
    server = await server_with(delays={"Originate": 0.5})  # still ringing
    first = asyncio.create_task(rooms_for(server).ring_in("acme-pbx", "1001", ROOM, CONSULT, "Sam", channel_id=LEG))
    await until_seen(server, "Originate")
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    await until_seen(server, "Hangup")
    assert sent(server, "Hangup")[0]["Channel"] == LEG
    await server.stop()


async def test_move_in_sets_the_room_then_redirects():
    server = await server_with()
    assert await rooms_for(server).move_in("PJSIP/acme-pbx-0000001", ROOM) is True
    actions = [a for a in server.actions if a["Action"] in ("Setvar", "Redirect")]
    assert [a["Action"] for a in actions] == ["Setvar", "Redirect"]
    assert (actions[0]["Variable"], actions[0]["Value"], actions[0]["Channel"]) == (
        "KEEVAH_MEETING_ROOM", ROOM, "PJSIP/acme-pbx-0000001")
    assert (actions[1]["Context"], actions[1]["Exten"], actions[1]["Priority"]) == ("keevah-meeting", "join", "1")
    assert actions[1]["Channel"] == "PJSIP/acme-pbx-0000001"
    await server.stop()


async def test_move_in_refuses_unsafe_values_and_reports_a_failed_redirect():
    server = await server_with(fail={"Redirect"})
    rooms = rooms_for(server)
    assert await rooms.move_in("", ROOM) is False
    assert await rooms.move_in("PJSIP/a-1", "keevah-a,b") is False
    assert not sent(server, "Setvar")
    assert await rooms.move_in("PJSIP/a-1", ROOM) is False
    await server.stop()


async def test_members_reads_the_list():
    events = [
        {"Conference": ROOM, "CallerIDNum": "0501234567", "CallerIDName": "Sam", "Channel": "PJSIP/acme-pbx-0000001",
         "Uniqueid": "1760000000.1"},
        {"Conference": ROOM, "CallerIDNum": "1001", "CallerIDName": "Meeting: Lee", "Channel": "PJSIP/acme-pbx-0000002"},
    ]
    server = await server_with(lists={"ConfbridgeList": events})
    members = await rooms_for(server).members(ROOM)
    assert members == [
        RoomMember(channel="PJSIP/acme-pbx-0000001", uniqueid="1760000000.1", number="0501234567", name="Sam"),
        RoomMember(channel="PJSIP/acme-pbx-0000002", uniqueid="", number="1001", name="Meeting: Lee")]
    assert sent(server, "ConfbridgeList")[0]["Conference"] == ROOM
    await server.stop()


@pytest.mark.parametrize("message", ["No active conferences.", "No Conference by that name found."])
async def test_members_empty_room_is_empty_not_unknown(message):
    server = await server_with(errors={"ConfbridgeList": message})
    assert await rooms_for(server).members(ROOM) == []
    await server.stop()


async def test_members_permission_denied_is_unknown(caplog):
    server = await server_with(errors={"ConfbridgeList": "Permission denied"})
    rooms = rooms_for(server)
    with caplog.at_level(logging.WARNING, "telephony.rooms"):
        assert await rooms.members(ROOM) is None
        assert await rooms.members(ROOM) is None
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "reporting" in warnings[0].getMessage()
    await server.stop()


async def test_members_without_app_confbridge_says_so_once(caplog):
    """Review Focus 2: without app_confbridge, Asterisk has no ConfbridgeList action at all."""
    server = await server_with(errors={"ConfbridgeList": "Invalid/unknown command"})
    rooms = rooms_for(server)
    with caplog.at_level(logging.WARNING, "telephony.rooms"):
        assert await rooms.members(ROOM) is None
        assert await rooms.members(ROOM) is None
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "app_confbridge" in warnings[0] and "module show like confbridge" in warnings[0]
    await server.stop()


async def test_members_other_failure_is_unknown():
    server = await server_with(errors={"ConfbridgeList": "Something broke"})
    assert await rooms_for(server).members(ROOM) is None
    await server.stop()


async def test_members_refuses_an_unsafe_room():
    server = await server_with()
    assert await rooms_for(server).members("a\r\nb") is None
    assert not sent(server, "ConfbridgeList")
    await server.stop()


async def test_hang_up():
    server = await server_with()
    rooms = rooms_for(server)
    assert await rooms.hang_up("PJSIP/acme-pbx-0000002") is True
    assert sent(server, "Hangup")[0]["Channel"] == "PJSIP/acme-pbx-0000002"
    assert await rooms.hang_up("") is False
    await server.stop()


async def test_hang_up_failure_is_false():
    server = await server_with(fail={"Hangup"})
    assert await rooms_for(server).hang_up("PJSIP/a-1") is False
    await server.stop()


async def test_rooms_lists_only_keevah_rooms():
    events = [{"Conference": ROOM}, {"Conference": "somebody-elses"}, {"Conference": "keevah-other"}]
    server = await server_with(lists={"ConfbridgeListRooms": events})
    assert await rooms_for(server).rooms() == [ROOM, "keevah-other"]
    await server.stop()


async def test_rooms_none_open_is_empty_and_failure_is_unknown():
    server = await server_with(errors={"ConfbridgeListRooms": "No active conferences."})
    assert await rooms_for(server).rooms() == []
    await server.stop()
    server = await server_with(errors={"ConfbridgeListRooms": "Permission denied"})
    assert await rooms_for(server).rooms() is None
    await server.stop()


def test_room_name_round_trip():
    u = str(uuid.uuid4())
    assert room_name(u) == f"keevah-{u}"
    assert room_call_uuid(room_name(u)) == u
    assert room_call_uuid("other") is None
    assert room_call_uuid("keevah-") is None


# FakeRooms, which the meeting registry's tests drive.

async def _ring(rooms, dial="1001"):
    from tests.test_call_session import FakeConsults  # noqa: PLC0415
    rooms.consults = rooms.consults or FakeConsults()
    consult = rooms.consults.open_consult("call-1", {}, ask_notes=False, settings={})
    consult.on_bridge = lambda result: None  # what the caller's side sets: without it a yes still finishes as "decline"
    answered = await rooms.ring_in("acme-pbx", dial, "keevah-call-1", consult.consult_id, "Sam", channel_id=LEG)
    return answered, consult


async def until_leg_done(rooms):
    while rooms._legs:
        await asyncio.sleep(0.005)


@pytest.mark.parametrize("decision,result", [("accepted", "accept"), ("declined", "decline"),
                                             ("no_answer", "decline")])
async def test_fake_rooms_plays_the_leg_through_the_consult(decision, result):
    from tests.meeting_fakes import FakeRooms  # noqa: PLC0415
    rooms = FakeRooms(decision=decision)
    answered, consult = await _ring(rooms)
    assert answered is True
    await until_leg_done(rooms)
    assert consult.started.is_set() and rooms.leg_results == [result]
    assert rooms.rung[0]["dial"] == "1001"


async def test_fake_rooms_no_answer_and_never_reaches_consult():
    from tests.meeting_fakes import FakeRooms  # noqa: PLC0415
    rooms = FakeRooms(answer={"1001": False})
    assert (await _ring(rooms))[0] is False
    rooms = FakeRooms(reaches_consult=False)
    answered, consult = await _ring(rooms)
    await until_leg_done(rooms)
    assert answered is True and not consult.started.is_set() and rooms.leg_results == []


async def test_fake_rooms_can_be_cancelled_while_ringing():
    from tests.meeting_fakes import FakeRooms, member  # noqa: PLC0415
    rooms = FakeRooms(ring_gate=asyncio.Event())
    ring = asyncio.create_task(_ring(rooms))
    while not rooms.rung:
        await asyncio.sleep(0.005)
    ring.cancel()
    with pytest.raises(asyncio.CancelledError):
        await ring
    assert rooms.cancelled == [LEG] and rooms.hung_up == [LEG]
    rooms.members_by_room[ROOM] = [member()]
    assert await rooms.members(ROOM) == [member()] and await rooms.rooms() == [ROOM]
    rooms.fail_members = True
    assert await rooms.members(ROOM) is None and await rooms.rooms() is None


def test_example_config_has_the_meeting_context_and_the_reporting_permission():
    from pathlib import Path  # noqa: PLC0415
    root = Path(__file__).parent.parent / "asterisk"
    dialplan = (root / "extensions.conf.example").read_text()
    context = dialplan.split("\n[keevah-meeting]\n", 1)[1]
    assert "exten => s,1," in context and "exten => join,1," in context and "ConfBridge(${KEEVAH_MEETING_ROOM})" in context
    assert "GotoIf($[\"${KEEVAH_CONSULT_RESULT}\" = \"accept\"]?join,1)" in context
    write = next(line for line in (root / "manager.conf.example").read_text().splitlines() if line.startswith("write"))
    assert "reporting" in write.split(",")[-1]


NOTES = "4b2f6a1e-7c3d-4e58-9a10-2d8e5f7a9b01"


async def test_add_keeva_originates_a_local_leg_into_the_room():
    server = await server_with()
    leg = await rooms_for(server).add_keeva(ROOM, NOTES)
    (originate,) = sent(server, "Originate")
    assert originate["Channel"] == "Local/keeva@keevah-meeting/n"
    assert (originate["Application"], originate["Data"]) == ("ConfBridge", ROOM)
    assert originate["Variable"] == f"_KEEVAH_NOTES_UUID={NOTES}"
    assert leg == originate["ChannelId"] and leg
    await server.stop()


async def test_add_keeva_raises_when_ami_refuses():
    server = await server_with(errors={"Originate": "Originate failed"})
    with pytest.raises(RoomError):
        await rooms_for(server).add_keeva(ROOM, NOTES)
    await server.stop()


async def test_add_keeva_refuses_an_unsafe_value():
    server = await server_with()
    with pytest.raises(RoomError):
        await rooms_for(server).add_keeva(ROOM, "x\r\nAction: Hangup")
    assert sent(server, "Originate") == []
    await server.stop()
