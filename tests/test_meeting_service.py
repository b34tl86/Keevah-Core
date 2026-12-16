"""Meetings (#57) in the telephony service: the dashboard's meeting commands reach the call's meeting, or the call Keeva
is handling, which first becomes a meeting (the presser's own phone rung, the caller moved into the room); meetings
carry on across a restart and stop when the service does.

No PBX: FakeRooms plays Asterisk's rooms (tests/meeting_fakes.py), reaching the service's consults as Asterisk would."""
import asyncio
import json
import uuid
from datetime import datetime
from types import SimpleNamespace

from backend.config import settings
from telephony import service as service_module
from telephony.audiosocket import KIND_UUID, encode_frame
from telephony.call_session import CallContext
from telephony.control import serve_control
from telephony.meetings import Target
from telephony.service import TelephonyService
from tests.meeting_fakes import FakeRooms
from tests.test_call_session import (
    CHANNEL,
    FAST,
    UUID,
    FakeBackend,
    FakeBridge,
    FakeTransferer,
    FakeWriter,
    MovingRooms,
    assert_valid_ingest,
    summarizer,
    until,
)

GUEST = {"kind": "staff", "dial": "1002", "label": "Ahmed Saleh"}
HANDLERS = {"put_through", "meeting_add", "meeting_drop", "meeting_end", "meeting_notes"}


def make_service(tmp_path, rooms=None):
    rooms = rooms if rooms is not None else FakeRooms()
    backend = FakeBackend()
    service = TelephonyService(backend, lambda config: FakeBridge(), FakeTransferer(), summarizer, timing=FAST,
                               dead_letter_dir=tmp_path / "failed_ingest", rooms=rooms,
                               meetings_dir=tmp_path / "meetings")
    rooms.consults = SimpleNamespace(opened=service.consults)  # the legs reach the service's consults
    service.meetings.poll_seconds = 0.01
    return service, rooms, backend


def keeva_call(service):
    """A call Keeva is handling, brought to the service by Asterisk's AudioSocket."""
    service.pending[UUID] = CallContext(
        call_uuid=UUID, tenant_id=7, caller_id="+15550001111", channel=CHANNEL, trunk="acme-pbx",
        config={"tenant_name": "Acme", "ai_persona_prompt": "Be kind.", "meetings_enabled": True,
                "noise_reduction": False}, started_at=datetime(2026, 12, 8, 10, 0))
    reader = asyncio.StreamReader()
    reader.feed_data(encode_frame(KIND_UUID, uuid.UUID(UUID).bytes))
    return asyncio.create_task(service.handle_audiosocket(reader, FakeWriter())), reader


def add(**overrides) -> dict:
    return {"action": "meeting_add", "call_uuid": UUID, "by": "Sam Lee", "user_id": 5, "host_extension": "1001",
            "target": GUEST, **overrides}


class Untouchable:
    """A call's session that mustn't be used."""

    def __getattr__(self, name):
        raise AssertionError(f"the call's session was used ({name})")


async def test_add_on_a_call_keeva_is_handling_makes_it_a_meeting_then_adds(tmp_path):
    """The presser's own phone first, then the caller is moved into the room (which ends Keeva's part), then the one
    they asked for is rung and asked. End records the meeting, with the call's own record, once."""
    service, rooms, backend = make_service(tmp_path, MovingRooms())
    handling, reader = keeva_call(service)
    rooms.reader = reader
    await until(lambda: UUID in service.sessions)
    session = service.sessions[UUID]
    assert session.meetings is service.meetings
    await until(lambda: any(t.get_name() == "silence" for t in session._tasks))
    try:
        assert await asyncio.wait_for(service.meeting_add(add()), 5) == "added"
        meeting = service.meetings.meetings[UUID]
        assert [(p.kind, p.label, p.state) for p in meeting.people] == [
            ("caller", "+15550001111", "in"), ("staff", "Sam Lee", "in"), ("staff", "Ahmed Saleh", "in")]
        assert [r["dial"] for r in rooms.rung] == ["1001", "1002"] and rooms.moved == [(CHANNEL, meeting.room)]
        await asyncio.wait_for(handling, 3)
        assert UUID not in service.sessions and backend.ingested == []

        assert await service.meeting_end({"action": "meeting_end", "call_uuid": UUID, "by": "Sam Lee"}) == "ended"
        await until(lambda: backend.ingested)
        ((tenant_id, record),) = backend.ingested
        assert tenant_id == 7 and record["kind"] == "meeting" and record["end_reason"] == "meeting"
        assert record["meeting"]["end_reason"] == "ended" and len(record["meeting"]["people"]) == 3
        assert_valid_ingest(record)
        assert await service.meeting_end({"action": "meeting_end", "call_uuid": UUID, "by": "Sam Lee"}) \
            == "not_found"
    finally:
        await service.meetings.stop()


async def test_the_presser_not_answering_is_the_answer(tmp_path):
    service, rooms, backend = make_service(tmp_path, FakeRooms(answer={"1001": False}))
    handling, reader = keeva_call(service)
    await until(lambda: UUID in service.sessions and any(t.get_name() == "silence"
                                                        for t in service.sessions[UUID]._tasks))
    assert await asyncio.wait_for(service.meeting_add(add()), 3) == "host_no_answer"
    assert [r["dial"] for r in rooms.rung] == ["1001"] and service.meetings.meetings == {}
    reader.feed_eof()
    await asyncio.wait_for(handling, 3)
    ((_, payload),) = backend.ingested
    assert "kind" not in payload


async def test_add_on_a_meeting_goes_to_the_meeting(tmp_path, monkeypatch):
    service, _, _ = make_service(tmp_path)
    asked = []

    async def adding(call_uuid, target, *, by, user_id):
        asked.append((call_uuid, target, by, user_id))
        return "added"

    monkeypatch.setattr(service.meetings, "add", adding)
    service.meetings.meetings[UUID] = SimpleNamespace(call_uuid=UUID)
    service.sessions[UUID] = Untouchable()  # still winding down: the meeting is what counts
    outside = {"kind": "outside", "dial": "90501234567", "label": "050 123 4567", "number": "+971501234567"}
    assert await service.meeting_add(add(host_extension=None, target=outside)) == "added"
    assert asked == [(UUID, Target("outside", "90501234567", "050 123 4567", "+971501234567"), "Sam Lee", 5)]


async def test_unknown_calls_and_a_presser_without_an_extension(tmp_path):
    service, rooms, _ = make_service(tmp_path)
    assert await service.meeting_add(add()) == "not_found"
    assert await service.meeting_drop({"action": "meeting_drop", "call_uuid": UUID, "person_id": "0a1b2c3d",
                                       "by": "Sam Lee", "user_id": 5}) == "not_found"
    assert await service.meeting_end({"action": "meeting_end", "call_uuid": UUID, "by": "Sam Lee"}) == "not_found"
    service.sessions[UUID] = Untouchable()
    assert await service.meeting_add(add(host_extension=None)) == "no_extension"
    assert rooms.rung == []

    # A line without rooms can't hold meetings at all.
    bare = TelephonyService(FakeBackend(), None, FakeTransferer(), summarizer, timing=FAST)
    assert bare.meetings is None
    assert await bare.meeting_add(add()) == "not_found"
    assert await bare.meeting_end({"action": "meeting_end", "call_uuid": UUID, "by": "Sam Lee"}) == "not_found"


async def test_drop_and_end_go_to_the_meeting(tmp_path, monkeypatch):
    service, _, _ = make_service(tmp_path)
    seen = []

    async def drop(call_uuid, person_id, *, by, user_id):
        seen.append(("drop", call_uuid, person_id, by, user_id))
        return "dropped"

    async def end(call_uuid, *, by):
        seen.append(("end", call_uuid, by))
        return "ended"

    monkeypatch.setattr(service.meetings, "drop", drop)
    monkeypatch.setattr(service.meetings, "end", end)
    assert await service.meeting_drop({"action": "meeting_drop", "call_uuid": UUID, "person_id": "0a1b2c3d",
                                       "by": "Sam Lee", "user_id": 5}) == "dropped"
    assert await service.meeting_end({"action": "meeting_end", "call_uuid": UUID, "by": "Sam Lee"}) == "ended"
    assert seen == [("drop", UUID, "0a1b2c3d", "Sam Lee", 5), ("end", UUID, "Sam Lee")]


async def test_notes_on_and_off_go_to_the_meeting(tmp_path, monkeypatch):
    service, _, _ = make_service(tmp_path)
    seen = []

    async def on(call_uuid, *, by):
        seen.append(("on", call_uuid, by))
        return "unavailable"

    async def off(call_uuid, *, by, reason="asked"):
        seen.append(("off", call_uuid, by))
        return "stopped"

    monkeypatch.setattr(service.meetings, "notes_on", on)
    monkeypatch.setattr(service.meetings, "notes_off", off)
    assert await service.meeting_notes({"action": "meeting_notes", "call_uuid": UUID, "on": True, "by": "Sam"}) \
        == "unavailable"
    assert await service.meeting_notes({"action": "meeting_notes", "call_uuid": UUID, "on": False, "by": "Sam"}) \
        == "stopped"
    assert seen == [("on", UUID, "Sam"), ("off", UUID, "Sam")]

    bare = TelephonyService(FakeBackend(), None, FakeTransferer(), summarizer, timing=FAST)
    assert await bare.meeting_notes({"action": "meeting_notes", "call_uuid": UUID, "on": True, "by": "Sam"}) \
        == "unavailable"
    assert await bare.meeting_notes({"action": "meeting_notes", "call_uuid": UUID, "on": False, "by": "Sam"}) \
        == "not_found"


async def _notes_at_start(tmp_path, monkeypatch, outcome):
    """A call Keeva is handling becomes a meeting with notes asked for. Returns what was seen, and the result."""
    service, rooms, _ = make_service(tmp_path, MovingRooms())
    handling, reader = keeva_call(service)
    rooms.reader = reader
    await until(lambda: UUID in service.sessions)
    await until(lambda: any(t.get_name() == "silence" for t in service.sessions[UUID]._tasks))
    seen = {"requested_at_ring": [], "notes_on": []}
    real_ring, real_notes_on = service.meetings.ring, service.meetings.notes_on

    async def ring(meeting, *args, **kwargs):
        seen["requested_at_ring"].append(meeting.notes_requested)  # before the presser and the guest hear anything
        return await real_ring(meeting, *args, **kwargs)

    async def notes_on(call_uuid, *, by):
        meeting = service.meetings.meetings[call_uuid]
        seen["notes_on"].append((call_uuid, by, meeting.opened))
        return outcome if outcome is not None else await real_notes_on(call_uuid, by=by)

    monkeypatch.setattr(service.meetings, "ring", ring)
    monkeypatch.setattr(service.meetings, "notes_on", notes_on)
    try:
        result = await asyncio.wait_for(service.meeting_add(add(notes=True)), 5)
        await asyncio.wait_for(handling, 3)
        return seen, result, service.meetings.meetings[UUID]
    finally:
        await service.meetings.stop()


async def test_notes_asked_for_at_start_are_requested_before_anyone_rings_then_switched_on(tmp_path, monkeypatch):
    seen, result, meeting = await _notes_at_start(tmp_path, monkeypatch, "started")
    assert result == "added"
    assert seen["requested_at_ring"] == [True, True]  # the presser, then the guest
    assert seen["notes_on"] == [(UUID, "Sam Lee", True)]  # once the room is open
    assert meeting.notes_requested is True


async def test_notes_that_do_not_start_are_said_so_and_the_notice_stops(tmp_path, monkeypatch):
    # The real notes_on (no settings here: "unavailable"), which turns the notice off itself (final review S2).
    seen, result, meeting = await _notes_at_start(tmp_path, monkeypatch, None)
    assert result == "added:notes_failed"
    assert meeting.notes_requested is False and meeting.notes_session is None


async def test_notes_are_not_asked_for_unless_ticked(tmp_path, monkeypatch):
    service, rooms, _ = make_service(tmp_path)
    called = []

    async def notes_on(call_uuid, *, by):
        called.append(call_uuid)
        return "started"

    async def adding(call_uuid, target, *, by, user_id):
        return "added"

    monkeypatch.setattr(service.meetings, "notes_on", notes_on)
    monkeypatch.setattr(service.meetings, "add", adding)
    service.meetings.meetings[UUID] = SimpleNamespace(call_uuid=UUID)
    assert await service.meeting_add(add(notes=True)) == "added"  # already a meeting: the switch is the way
    assert await service.meeting_add(add()) == "added"
    assert called == []


async def test_start_resumes_meetings_and_answers_all_four_commands(tmp_path, monkeypatch):
    service, _, _ = make_service(tmp_path)
    handlers, order = {}, []

    async def fake_serve(port, secret, given):
        handlers.update(given)
        return SimpleNamespace(close=lambda: None, wait_closed=_nothing)

    async def resume():
        order.append("resume")
        return 1

    async def stop():
        order.append("stop")

    monkeypatch.setattr(service_module, "serve_control", fake_serve)
    monkeypatch.setattr(service.meetings, "resume", resume)
    monkeypatch.setattr(service.meetings, "stop", stop)
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0, control_port=1, control_secret="x" * 16)
    assert set(handlers) == HANDLERS and order == ["resume"]
    await asyncio.wait_for(service.shutdown(servers, grace=0.1), 3)
    assert order == ["resume", "stop"]

    # A meeting command that fails unexpectedly still gets an answer on the control port.
    async def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(service.meetings, "end", broken)
    server = await serve_control(0, settings.internal_api_secret, handlers)
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
        writer.write(json.dumps({"secret": settings.internal_api_secret, "action": "meeting_end", "call_uuid": UUID,
                                 "by": "Sam Lee"}).encode() + b"\n")
        await writer.drain()
        assert json.loads(await asyncio.wait_for(reader.readline(), 3)) == {"ok": False, "result": "failed"}
        writer.close()
    finally:
        server.close()
        await server.wait_closed()


async def test_a_meeting_saved_before_a_restart_is_resumed_at_start(tmp_path):
    first, rooms, _ = make_service(tmp_path, FakeRooms())
    ctx = CallContext(call_uuid=UUID, tenant_id=7, caller_id="+15550001111", channel=CHANNEL, trunk="acme-pbx",
                      config={}, started_at=datetime(2026, 12, 8, 10, 0))
    meeting = first.meetings.create(ctx, asked_by="Sam Lee", user_id=5, brief={}, settings={})
    assert await first.meetings.ring(meeting, Target("host", "1001", "Sam Lee"), by="Sam Lee", user_id=5,
                                     direct=True) == "added"
    assert await first.meetings.admit_caller(meeting)
    await first.meetings.stop()

    second, _, backend = make_service(tmp_path, rooms)
    servers = await second.start("127.0.0.1", 0, "127.0.0.1", 0)
    try:
        assert UUID in second.meetings.meetings and second.meetings.meetings[UUID].opened
        assert backend.live[-1]["status"] == "meeting"
    finally:
        await asyncio.wait_for(second.shutdown(servers, grace=0.1), 3)
    assert (tmp_path / "meetings" / f"{UUID}.meeting.enc").exists()  # stopped, not ended: it carries on next time


async def _nothing():
    return None


async def test_an_audiosocket_for_a_notes_uuid_goes_to_its_session(tmp_path):
    """Keeva's own leg in a room connects to the notes session registered under its uuid, not to a call."""
    service, _, _ = make_service(tmp_path)
    notes_uuid = str(uuid.uuid4())
    ran = []

    class Session:
        async def run(self, reader, writer):
            ran.append((reader, writer))

    service.meetings.notes[notes_uuid] = Session()
    reader = asyncio.StreamReader()
    reader.feed_data(encode_frame(KIND_UUID, uuid.UUID(notes_uuid).bytes))
    writer = FakeWriter()
    await asyncio.wait_for(service.handle_audiosocket(reader, writer), 3)
    assert ran == [(reader, writer)] and notes_uuid not in service.meetings.notes


# ------------------------------------------------------------------ the notice each joiner hears (#57)


async def _notice_exchange(service, room, *, write=b"") -> dict:
    from telephony.fastagi import serve_fastagi

    async def nothing(env):
        return {}

    server = await serve_fastagi("127.0.0.1", 0, nothing, meeting_notice=service.meeting_notice)
    port = server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"agi_request: agi://127.0.0.1:4573/meeting-notice\nagi_arg_1: {room}\n\n".encode())
    await writer.drain()
    variables = {}
    while line := await asyncio.wait_for(reader.readline(), 3):
        text = line.decode().strip()
        if text.startswith("SET VARIABLE"):
            _, _, name, value = text.split(" ", 3)
            variables[name] = value.strip('"')
        writer.write(b"200 result=1\n")
        await writer.drain()
    writer.close()
    server.close()
    await server.wait_closed()
    return variables


def _recorded(tmp_path) -> str:
    from backend.services import ai_notice

    key = ai_notice.meeting_notice_key("Aoede", "m")
    (tmp_path / "notices").mkdir(exist_ok=True)
    (tmp_path / "notices" / f"{key}.pcm").write_bytes(b"\x10\x00" * 4800)
    return key


def _service_with_meeting(tmp_path, *, notes: bool, key: str | None):
    from telephony.meetings import Meeting

    service, _, _ = make_service(tmp_path)
    service.notice_dir = tmp_path / "notices"
    meeting = Meeting(call_uuid=UUID, tenant_id=7, room=f"keevah-{UUID}", trunk="acme-pbx", asked_by="Sam Lee",
                      asked_by_user_id=5, started_at=datetime(2026, 12, 15, 10, 0), max_people=6, brief={},
                      settings={"meeting_notice_key": key} if key else {}, notes_requested=notes)
    service.meetings.meetings[UUID] = meeting
    return service


async def test_a_leg_joining_a_meeting_with_notes_hears_the_notice(tmp_path):
    service = _service_with_meeting(tmp_path, notes=True, key=_recorded(tmp_path))
    variables = await _notice_exchange(service, f"keevah-{UUID}")
    audio_uuid = variables["KEEVAH_NOTICE_UUID"]
    reader = asyncio.StreamReader()
    reader.feed_data(encode_frame(KIND_UUID, uuid.UUID(audio_uuid).bytes))
    writer = FakeWriter()
    await asyncio.wait_for(service.handle_audiosocket(reader, writer), 5)
    assert any(writer.data) and writer.closed
    # Once: the uuid is single use.
    again = asyncio.StreamReader()
    again.feed_data(encode_frame(KIND_UUID, uuid.UUID(audio_uuid).bytes))
    quiet = FakeWriter()
    await asyncio.wait_for(service.handle_audiosocket(again, quiet), 5)
    assert not any(quiet.data)


async def test_a_leg_joining_a_meeting_without_notes_hears_nothing(tmp_path):
    service = _service_with_meeting(tmp_path, notes=False, key=_recorded(tmp_path))
    assert await _notice_exchange(service, f"keevah-{UUID}") == {}
    assert service._notice_audio == {}


async def test_a_missing_recording_or_room_hears_nothing_and_the_join_goes_on(tmp_path):
    from backend.services import ai_notice

    missing = ai_notice.meeting_notice_key("Aoede", "never-recorded")
    service = _service_with_meeting(tmp_path, notes=True, key=missing)
    assert await _notice_exchange(service, f"keevah-{UUID}") == {}
    assert await _notice_exchange(service, "keevah-00000000-0000-0000-0000-000000000000") == {}
    assert await _notice_exchange(service, "somebody-elses-room") == {}


async def test_a_notice_that_fails_to_load_is_marked_missed(tmp_path, monkeypatch):
    service = _service_with_meeting(tmp_path, notes=True, key=_recorded(tmp_path))

    def broken(key, folder):
        raise OSError("disk gone")

    monkeypatch.setattr(service_module.notice, "load", broken)
    assert await _notice_exchange(service, f"keevah-{UUID}") == {}
    assert service.meetings.meetings[UUID].notice_missed is True  # Keeva plays it when she is in the room


async def test_after_a_restart_with_notes_pending_joiners_hear_no_notice(tmp_path):
    key = _recorded(tmp_path)
    first, rooms, _ = make_service(tmp_path, FakeRooms())
    ctx = CallContext(call_uuid=UUID, tenant_id=7, caller_id="+15550001111", channel=CHANNEL, trunk="acme-pbx",
                      config={}, started_at=datetime(2026, 12, 8, 10, 0))
    meeting = first.meetings.create(ctx, asked_by="Sam Lee", user_id=5, brief={}, settings={"meeting_notice_key": key},
                                    notes_requested=True)
    assert await first.meetings.ring(meeting, Target("host", "1001", "Sam Lee"), by="Sam Lee", user_id=5,
                                     direct=True) == "added"
    assert await first.meetings.admit_caller(meeting)
    await first.meetings.stop()  # notes never started: the request was still pending

    second, _, _ = make_service(tmp_path, rooms)
    second.notice_dir = tmp_path / "notices"
    try:
        assert await second.meetings.resume() == 1
        assert await _notice_exchange(second, f"keevah-{UUID}") == {}
    finally:
        await second.meetings.stop()
