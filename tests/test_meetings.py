"""Meetings (#57): MeetingRegistry rings people into a ConfBridge room through the warm transfer's screening, polls
the room for who's in, posts the live card, saves its state, ends the meeting and resumes after a restart.

No PBX: FakeRooms plays Asterisk (tests/meeting_fakes.py), FakeConsults the service's consult registry."""
import asyncio
import json
import logging
import os
import re
import stat
from datetime import datetime, timedelta, timezone

import pytest

from backend.services.crypto import decrypt_value, encrypt_value
from scripts.replay_failed_ingest import replay
from telephony import meetings as meetings_module
from telephony.call_session import CallContext
from telephony.consult import ACCEPTED, ConsultResult
from telephony.meetings import Meeting, MeetingRegistry, Person, Target
from telephony.rooms import room_name
from telephony.service import TelephonyService
from tests.meeting_fakes import FakeRooms, member
from tests.test_call_session import CHANNEL, FAST, UUID, FakeBackend, FakeConsults, assert_valid_ingest, until

ROOM = room_name(UUID)
BRIEF = {"caller_name": "John Doe", "saved_name": None, "number": "+15550001111", "caller_company": "Globex",
         "reason": "a disputed invoice"}
SETTINGS = {"tenant_name": "Acme", "receptionist_name": "Keeva", "gemini_api_key": "secret-gemini-key-123"}
HOST = Target("host", "1001", "Sam Lee")
GUEST = Target("staff", "1002", "Ahmed Saleh")
OUTSIDE = Target("outside", "90501234567", "050 123 4567", number="+971501234567")
LIVE_PERSON_KEYS = {"id", "label", "kind", "state", "joined_at", "user_id"}  # Task 7's LivePerson


def context(max_people=6, caller_id="+15550001111", caller_name="", call_uuid=UUID, config=None):
    return CallContext(call_uuid=call_uuid, tenant_id=7, caller_id=caller_id, channel=CHANNEL, trunk="acme-pbx",
                       config={"meetings_max_people": max_people, **(config or {})}, caller_name=caller_name,
                       started_at=datetime(2026, 12, 8, 10, 0, 0))


def call_payload(**extra):
    """What the call's CallSession hands over when its audio ends (CallSession._finish)."""
    started = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=5)
    return {"call_uuid": UUID, "caller_id": "+15550001111", "caller_name": "John Doe", "disposition": "completed",
            "duration_seconds": 120, "started_at": started.isoformat(),
            "ended_at": (started + timedelta(minutes=2)).isoformat(), "end_reason": "meeting",
            "transcripts": [{"speaker": "caller", "text": "It's about invoice 4401.", "timestamp_ms": 1200}], **extra}


class Rig:
    def __init__(self, tmp_path, *, backend=None, rooms=None, poll=0.01, heartbeat=600, summarizer=None):
        self.tmp_path = tmp_path
        self.consults = FakeConsults()
        self.rooms = rooms or FakeRooms()
        self.rooms.consults = self.consults
        self.backend = backend or FakeBackend()
        self.store = tmp_path / "meetings"
        self.registry = MeetingRegistry(self.rooms, self.consults, self.backend, timing=FAST, store_dir=self.store,
                                        poll_seconds=poll, heartbeat_seconds=heartbeat,
                                        dead_letter_dir=tmp_path / "failed_ingest", meeting_summarizer=summarizer)

    def create(self, **kwargs) -> Meeting:
        return self.registry.create(context(**kwargs), asked_by="Sam Lee", user_id=5, brief=BRIEF, settings=SETTINGS)

    async def open(self, **kwargs) -> Meeting:
        """A call that became a meeting: the presser's phone answered, then the caller was moved in."""
        meeting = self.create(**kwargs)
        assert await self.registry.ring(meeting, HOST, by="Sam Lee", user_id=5, direct=True) == "added"
        assert await self.registry.admit_caller(meeting) is True
        return meeting

    def person(self, meeting, label) -> Person:
        return next(p for p in meeting.people if p.label == label)

    def meeting_posts(self):
        return [u for u in self.backend.live if u.get("status") == "meeting"]


@pytest.fixture
async def rig(tmp_path):
    rig = Rig(tmp_path)
    yield rig
    await rig.registry.stop()


def saved_state(rig) -> dict:
    return json.loads(decrypt_value((rig.store / f"{UUID}.meeting.enc").read_text(encoding="utf-8")))


# ------------------------------------------------------------------ ringing people in


async def test_ring_adds_a_person_who_says_yes(rig):
    meeting = await rig.open()
    assert rig.rooms.moved == [(CHANNEL, ROOM)] and meeting.opened
    assert await rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "added"
    guest = rig.person(meeting, "Ahmed Saleh")
    assert guest.state == "in" and guest.joined_at is not None and guest.kind == "staff"
    assert guest.added_by == "Sam Lee" and guest.user_id is None  # only the presser's own phone is theirs
    assert rig.rooms.leg_results == ["accept", "accept"]  # a yes really finishes as "accept": on_bridge is set
    ring = rig.rooms.rung[-1]
    assert (ring["trunk"], ring["dial"], ring["room"], ring["label"]) == ("acme-pbx", "1002", ROOM, "John Doe")
    assert ring["channel_id"] == guest.channel
    consult = rig.consults.opened[ring["consult_id"]]
    assert consult.summary == {**BRIEF, "meeting": {"asked_by": "Sam Lee"}}
    assert consult.caller_channel == "" and not consult.direct and not consult.ask_notes
    assert consult.settings["gemini_api_key"] == SETTINGS["gemini_api_key"]  # the leg's own Gemini session needs it
    host_consult = rig.consults.opened[rig.rooms.rung[0]["consult_id"]]
    assert host_consult.direct and host_consult.caller_channel == ""
    post = rig.meeting_posts()[-1]
    assert post["call_uuid"] == UUID and post["tenant_id"] == 7
    people = post["meeting"]["people"]
    assert [(p["label"], p["state"]) for p in people] == [("John Doe", "in"), ("Sam Lee", "in"),
                                                          ("Ahmed Saleh", "in")]
    assert all(set(p) == LIVE_PERSON_KEYS and re.fullmatch(r"[0-9a-f]{8}", p["id"]) for p in people)
    assert people[1]["user_id"] == 5 and people[0]["kind"] == "caller" and people[1]["kind"] == "staff"
    assert set(post["meeting"]) == {"asked_by", "started_at", "max_people", "people", "notes"}
    assert post["meeting"]["notes"] is False
    assert post["meeting"]["asked_by"] == "Sam Lee" and post["meeting"]["max_people"] == 6
    json.dumps(post)  # posted as JSON


async def test_nothing_is_posted_before_the_caller_is_in(rig):
    """While the presser's phone rings, the call is still Keeva's: her session owns the live card."""
    meeting = rig.create()
    assert await rig.registry.ring(meeting, HOST, by="Sam Lee", user_id=5, direct=True) == "added"
    assert rig.backend.live == []
    assert await rig.registry.admit_caller(meeting) is True
    assert rig.meeting_posts() and meeting.people[0].state == "in"


async def test_add_waits_until_the_caller_is_in(rig):
    """While the call is still becoming a meeting (the presser's phone ringing, the caller being moved), Add someone
    is "busy" (Try again in a moment), not a meeting that doesn't exist."""
    rig.create()
    assert await rig.registry.add(UUID, GUEST, by="Ola Smith", user_id=9) == "busy"
    assert rig.rooms.rung == []
    assert await rig.registry.add("no-such-call", GUEST, by="Ola Smith", user_id=9) == "not_found"


async def test_rings_for_the_organisations_ring_time(rig):
    """As a warm transfer does (Timing.for_call): the organisation's ring_seconds, kept across a restart."""
    meeting = await rig.open(config={"ring_seconds": 40})
    assert meeting.ring_seconds == 40 and rig.rooms.rung[0]["ring_timeout"] == 40  # the presser's phone
    assert await rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "added"
    assert rig.rooms.rung[-1]["ring_timeout"] == 40
    assert saved_state(rig)["ring_seconds"] == 40
    meeting.ring_seconds = None  # a meeting resumed from an older state file: the service's ring time
    assert await rig.registry.add(UUID, Target("staff", "1003", "Mona"), by="Sam Lee", user_id=5) == "added"
    assert rig.rooms.rung[-1]["ring_timeout"] == FAST.ring_timeout


async def test_ring_reports_no_answer_and_decline(tmp_path):
    rig = Rig(tmp_path, rooms=FakeRooms(answer={"1002": False}))
    try:
        meeting = await rig.open()
        assert await rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "no_answer"
        rig.rooms.decision = "declined"
        assert await rig.registry.add(UUID, Target("department", "1003", "Billing"), by="Sam Lee",
                                      user_id=5) == "declined"
        rig.rooms.decision = "no_answer"  # a voicemail or a queue picked up
        assert await rig.registry.add(UUID, Target("department", "1004", "Sales"), by="Sam Lee",
                                      user_id=5) == "no_answer"
        states = [(p.label, p.state) for p in meeting.people]
        assert states == [("John Doe", "in"), ("Sam Lee", "in"), ("Ahmed Saleh", "no_answer"),
                          ("Billing", "declined"), ("Sales", "no_answer")]
        assert len(rig.rooms.members_by_room[ROOM]) == 2  # nobody who said no is in the room
        assert rig.meeting_posts()[-1]["meeting"]["people"][-1]["state"] == "no_answer"
        assert all(c.closed for c in rig.consults.opened.values())  # every leg's question is over
    finally:
        await rig.registry.stop()


async def test_ring_never_reaching_consult_warns_once(rig, caplog):
    meeting = await rig.open()
    rig.rooms.reaches_consult = False  # an Asterisk without [keevah-meeting]: the leg answers into nothing
    with caplog.at_level(logging.INFO, logger="telephony.meetings"):
        assert await rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "no_answer"
        assert await rig.registry.add(UUID, Target("staff", "1003", "Mona"), by="Sam Lee", user_id=5) == "no_answer"
    warnings = [r.getMessage() for r in caplog.records
                if r.levelno == logging.WARNING and r.name == "telephony.meetings"]
    assert len(warnings) == 1 and "[keevah-meeting]" in warnings[0] and "dialplan reload" in warnings[0]
    assert [p.state for p in meeting.people[2:]] == ["no_answer", "no_answer"]


async def test_only_a_caller_certainly_still_with_keeva_fails_to_be_admitted(rig):
    """admit_caller fails only when the move was refused and the caller's audio to Keeva is still open. A move refused
    after their audio closed (Asterisk moved them; its answer was lost) opens the meeting, and the poll decides: a read
    without them ends it, and their channel is hung up with everyone's, as nobody saw them leave."""
    meeting = rig.create()
    assert await rig.registry.ring(meeting, HOST, by="Sam Lee", user_id=5, direct=True) == "added"
    refused = []

    async def refuse(channel, room):
        refused.append(channel)
        return False

    rig.rooms.move_in = refuse
    assert await rig.registry.admit_caller(meeting, left_keeva=lambda: False) is False
    assert not meeting.opened and rig.backend.live == []
    rig.registry.call_finished(UUID, call_payload())
    assert await rig.registry.admit_caller(meeting, left_keeva=lambda: True) is True
    assert meeting.opened and refused == [CHANNEL, CHANNEL]
    await until(lambda: rig.backend.ingested)
    assert CHANNEL in rig.rooms.hung_up and meeting.people[1].channel in rig.rooms.hung_up
    ((_, record),) = rig.backend.ingested
    assert record["meeting"]["end_reason"] == "last_left" and record["meeting"]["people"][0]["outcome"] == "failed"
    assert_valid_ingest(record)


async def test_the_presser_answering_into_nothing_is_hung_up(rig):
    """The presser's own phone (direct: answering is the yes) answers on an Asterisk without [keevah-meeting]: its leg
    never reaches the consult, so it's hung up and the ring "failed", rather than left wherever it went."""
    meeting = rig.create()
    rig.rooms.reaches_consult = False
    assert await rig.registry.ring(meeting, HOST, by="Sam Lee", user_id=5, direct=True) == "failed"
    host = meeting.people[1]
    assert host.state == "failed" and host.channel in rig.rooms.hung_up and rig.rooms.cancelled == []


async def test_a_yes_whose_leg_never_joins_the_room_is_hung_up(tmp_path):
    """A yes, but ConfBridge never shows them (no app_confbridge): their leg is hung up and nobody is added."""
    rig = Rig(tmp_path)
    try:
        meeting = await rig.open()
        rig.rooms.join_on_accept = False
        assert await rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "failed"
        guest = rig.person(meeting, "Ahmed Saleh")
        assert guest.state == "failed" and guest.channel in rig.rooms.hung_up
    finally:
        await rig.registry.stop()


async def test_full_meeting_refuses_concurrently(rig):
    """Review Focus 4: two people press Add someone at the people limit. Exactly one phone rings."""
    meeting = await rig.open(max_people=3)  # the caller and the presser are in
    assert meeting.max_people == 3
    results = await asyncio.gather(rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5),
                                   rig.registry.add(UUID, Target("staff", "1003", "Mona"), by="Ola", user_id=6))
    assert sorted(results) == ["added", "full"]
    assert len(rig.rooms.rung) == 2  # the presser's phone, then exactly one more
    assert len(meeting.people) == 3


async def test_every_attempt_counts_toward_twenty(rig):
    """The live card shows at most 20 people and the record 30: 20 attempts, whatever came of them, is the most."""
    meeting = await rig.open()
    rig.rooms.answer = {str(n): False for n in range(2000, 2020)}
    results = [await rig.registry.add(UUID, Target("staff", str(2000 + n), f"P{n}"), by="Sam Lee", user_id=5)
               for n in range(19)]
    assert results == ["no_answer"] * 18 + ["full"]
    assert len(meeting.people) == 20 and meeting.count("in", "ringing") == 2


# ------------------------------------------------------------------ the poll


async def test_poll_marks_left_and_ends_with_one_left(rig):
    meeting = await rig.open()
    rig.registry.call_finished(UUID, call_payload())
    assert await rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "added"
    caller, host, guest = meeting.people

    rig.rooms.leave(ROOM, guest.channel)
    await until(lambda: guest.state == "left")
    assert guest.left_at is not None and guest.dropped_by is None and meeting.end_reason is None
    assert rig.meeting_posts()[-1]["meeting"]["people"][2]["state"] == "left"

    rig.rooms.leave(ROOM, CHANNEL)  # the caller hangs up: only the presser is left
    await until(lambda: rig.backend.ingested)
    assert meeting.end_reason == "last_left" and meeting.ended_by is None
    assert host.channel in rig.rooms.hung_up and caller.state == "left" and host.state == "left"
    assert rig.rooms.members_by_room[ROOM] == []
    ((tenant_id, payload),) = rig.backend.ingested
    assert tenant_id == 7 and payload["kind"] == "meeting" and len(payload["meeting"]["people"]) == 3
    assert payload["meeting"]["end_reason"] == "last_left" and payload["transcripts"] == call_payload()["transcripts"]
    assert [p["outcome"] for p in payload["meeting"]["people"]] == ["joined", "joined", "joined"]
    assert payload["duration_seconds"] >= 300  # the whole call, from Keeva's answer to the meeting's end
    assert_valid_ingest(payload)
    await until(lambda: rig.backend.live[-1] == {"call_uuid": UUID, "tenant_id": 7, "status": "ended"})
    await until(lambda: not (rig.store / f"{UUID}.meeting.enc").exists())
    assert UUID not in rig.registry.meetings


async def test_ami_down_is_not_empty(rig):
    """Review Focus 3: AMI can't be reached. Nobody is marked as left and the meeting goes on; polling resumes."""
    meeting = await rig.open()
    rig.registry.call_finished(UUID, call_payload())
    rig.rooms.fail_members = True
    rig.rooms.members_by_room[ROOM] = []  # whatever Asterisk would say, it can't say it
    reads = rig.rooms.member_reads
    await until(lambda: rig.rooms.member_reads >= reads + 5)
    assert [p.state for p in meeting.people] == ["in", "in"] and meeting.ended_at is None
    assert rig.backend.ingested == [] and rig.rooms.hung_up == []

    rig.rooms.fail_members = False  # back: the room really is empty now
    await until(lambda: rig.backend.ingested)
    assert meeting.end_reason == "last_left" and [p.state for p in meeting.people] == ["left", "left"]


async def test_a_quiet_meeting_is_posted_now_and_then(tmp_path):
    """The dashboard drops a card it hasn't heard of in 2 hours: a meeting nobody joins or leaves still says so."""
    rig = Rig(tmp_path, heartbeat=0.05)
    try:
        await rig.open()
        posts = len(rig.meeting_posts())
        await until(lambda: len(rig.meeting_posts()) >= posts + 3)
    finally:
        await rig.registry.stop()


# ------------------------------------------------------------------ drop, leave and end


async def test_drop_and_leave(tmp_path):
    rig = Rig(tmp_path, poll=60)  # no poll in between: drop alone changes the people
    try:
        meeting = await rig.open()
        assert await rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "added"
        caller, host, guest = meeting.people

        assert await rig.registry.drop(UUID, guest.id, by="Ola Smith", user_id=9) == "dropped"
        assert guest.state == "left" and guest.left_at is not None and guest.dropped_by == "Ola Smith"
        assert guest.channel in rig.rooms.hung_up
        assert await rig.registry.drop(UUID, guest.id, by="Ola Smith", user_id=9) == "not_found"

        assert await rig.registry.drop(UUID, host.id, by="Sam Lee", user_id=5) == "dropped"  # Leave
        assert host.state == "left" and host.dropped_by is None

        assert await rig.registry.drop(UUID, "00000000", by="Sam Lee", user_id=5) == "not_found"
        assert await rig.registry.drop("no-such-call", caller.id, by="Sam Lee", user_id=5) == "not_found"
        rig.rooms.ok = False  # Asterisk refuses the hang-up
        assert await rig.registry.drop(UUID, caller.id, by="Sam Lee", user_id=5) == "failed"
        assert caller.state == "in"
        assert rig.meeting_posts()[-1]["meeting"]["people"][2]["state"] == "left"
    finally:
        await rig.registry.stop()


async def test_drop_stops_a_phone_still_ringing(rig):
    """Drop on someone whose phone is ringing (or who is being asked): it stops, they're no answer, dropped by whoever
    pressed it, and the meeting goes on."""
    meeting = await rig.open()
    rig.registry.call_finished(UUID, call_payload())
    rig.rooms.ring_gate = asyncio.Event()
    adding = asyncio.create_task(rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5))
    await until(lambda: len(rig.rooms.rung) == 2)
    guest = meeting.people[2]
    assert await rig.registry.drop(UUID, guest.id, by="Ola Smith", user_id=9) == "dropped"
    assert await asyncio.wait_for(adding, 2) == "no_answer"  # not "ended": the meeting carries on
    assert rig.rooms.cancelled == [guest.channel] and guest.channel in rig.rooms.hung_up
    assert guest.state == "no_answer" and guest.dropped_by == "Ola Smith" and meeting.ended_at is None
    assert rig.meeting_posts()[-1]["meeting"]["people"][2]["state"] == "no_answer"
    assert await rig.registry.drop(UUID, guest.id, by="Ola Smith", user_id=9) == "not_found"

    # Answered, and being asked: the question ends and their leg is hung up.
    rig.rooms.ring_gate, rig.rooms.decision = None, None
    adding = asyncio.create_task(rig.registry.add(UUID, Target("staff", "1003", "Mona"), by="Sam Lee", user_id=5))
    await until(lambda: len(rig.rooms.rung) == 3)
    await until(lambda: rig.consults.opened[rig.rooms.rung[2]["consult_id"]].started.is_set())
    mona = meeting.people[3]
    assert await rig.registry.drop(UUID, mona.id, by="Ola Smith", user_id=9) == "dropped"
    assert await asyncio.wait_for(adding, 2) == "no_answer"
    await until(lambda: mona.channel in rig.rooms.hung_up and len(rig.rooms.leg_results) == 2)
    assert rig.rooms.leg_results[-1] == "decline" and mona.channel not in rig.rooms.cancelled
    assert [p.state for p in meeting.people] == ["in", "in", "no_answer", "no_answer"]

    assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
    await until(lambda: rig.backend.ingested)
    ((_, payload),) = rig.backend.ingested
    people = payload["meeting"]["people"]
    assert [(p["outcome"], p["dropped_by"]) for p in people[2:]] == [("no_answer", "Ola Smith"),
                                                                       ("no_answer", "Ola Smith")]
    assert_valid_ingest(payload)


async def test_end_stops_ringing_legs(rig):
    meeting = await rig.open()
    rig.registry.call_finished(UUID, call_payload())
    rig.rooms.ring_gate = asyncio.Event()  # the next phone rings until it's given up on
    adding = asyncio.create_task(rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5))
    await until(lambda: len(rig.rooms.rung) == 2)
    guest = meeting.people[2]
    assert guest.state == "ringing" and rig.meeting_posts()[-1]["meeting"]["people"][2]["state"] == "ringing"

    assert await rig.registry.end(UUID, by="Ola Smith") == "ended"
    assert await asyncio.wait_for(adding, 2) == "ended"
    assert rig.rooms.cancelled == [guest.channel] and guest.channel in rig.rooms.hung_up
    assert CHANNEL in rig.rooms.hung_up and meeting.people[1].channel in rig.rooms.hung_up
    assert meeting.end_reason == "ended" and meeting.ended_by == "Ola Smith"
    assert guest.state == "no_answer" and all(p.state == "left" for p in meeting.people[:2])
    await until(lambda: rig.backend.ingested)
    ((_, payload),) = rig.backend.ingested
    assert payload["meeting"]["ended_by"] == "Ola Smith" and payload["meeting"]["people"][2]["outcome"] == "no_answer"
    assert_valid_ingest(payload)
    assert await rig.registry.end(UUID, by="Ola Smith") == "not_found"
    assert await rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "not_found"


async def joined_between_checks(rig, monkeypatch) -> tuple[Person, asyncio.Task]:
    """A guest says yes and joins the room, and the poll sees them there ("in") while their ring is still between two
    looks at the room."""
    monkeypatch.setattr(meetings_module, "JOIN_CHECK_SECONDS", 5)  # one look, then a wait of consult_bridge (0.5 s)
    meeting = await rig.open()
    rig.registry.call_finished(UUID, call_payload())
    rig.rooms.join_on_accept = False  # ConfBridge() is slow to show them: the ring's first look finds nobody
    adding = asyncio.create_task(rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5))
    await until(lambda: len(rig.rooms.leg_results) == 2)  # their yes
    await asyncio.sleep(0.05)  # the ring has looked once and is waiting
    guest = meeting.people[2]
    rig.rooms.members_by_room[ROOM].append(member(channel="PJSIP/1002-00000009", uniqueid=guest.channel))
    await until(lambda: guest.state == "in")  # the poll saw them
    assert not adding.done()
    return guest, adding


async def test_end_hangs_up_someone_who_joined_while_their_ring_looked_for_them(rig, monkeypatch):
    guest, adding = await joined_between_checks(rig, monkeypatch)
    assert await rig.registry.end(UUID, by="Ola Smith") == "ended"
    assert await asyncio.wait_for(adding, 2) == "ended"
    assert guest.channel in rig.rooms.hung_up and rig.rooms.members_by_room[ROOM] == []  # nobody left alone in it
    assert guest.state == "left" and guest.joined_at is not None and guest.left_at is not None
    await until(lambda: rig.backend.ingested)
    ((_, payload),) = rig.backend.ingested
    assert payload["meeting"]["people"][2]["outcome"] == "joined"
    assert_valid_ingest(payload)


async def test_drop_of_someone_who_joined_while_their_ring_looked_for_them(rig, monkeypatch, caplog):
    guest, adding = await joined_between_checks(rig, monkeypatch)
    with caplog.at_level(logging.WARNING, logger="telephony.meetings"):
        assert await rig.registry.drop(UUID, guest.id, by="Ola Smith", user_id=9) == "dropped"
        assert await asyncio.wait_for(adding, 2) == "added"  # they were added, then dropped: not "failed"
    assert guest.state == "left" and guest.dropped_by == "Ola Smith" and guest.joined_at is not None
    assert rig.rooms.hung_up.count(guest.channel) == 1  # dropped once, not hung up again as "never joined"
    # warnings only: an earlier test can leave logging at INFO, and the setup above logs at INFO
    assert not [r for r in caplog.records if r.name == "telephony.meetings" and r.levelno >= logging.WARNING]
    assert guest.record()["outcome"] == "joined"


async def test_end_hangs_up_a_leg_still_being_asked(rig):
    """Their phone answered and Keeva is asking them when End comes: the question ends and their leg is hung up, so a
    yes can't land them alone in an empty room."""
    meeting = await rig.open()
    rig.rooms.decision = None  # never decides
    adding = asyncio.create_task(rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5))
    await until(lambda: len(rig.rooms.rung) == 2)
    await until(lambda: rig.consults.opened[rig.rooms.rung[1]["consult_id"]].started.is_set())  # being asked
    guest = meeting.people[2]
    assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
    assert await asyncio.wait_for(adding, 2) == "ended"
    await until(lambda: guest.channel in rig.rooms.hung_up and len(rig.rooms.leg_results) == 2)
    assert rig.rooms.leg_results[1] == "decline" and guest.state == "no_answer"
    assert rig.rooms.cancelled == []  # it had answered: not a ring given up, a leg hung up


async def test_someone_joining_during_a_read_isnt_taken_for_a_leaver(tmp_path):
    rig = Rig(tmp_path, poll=60)  # the test runs the poll's ticks itself
    try:
        meeting = await rig.open()
        before = list(rig.rooms.members_by_room[ROOM])  # the caller and the presser
        reading, release, real = asyncio.Event(), asyncio.Event(), rig.rooms.members

        async def slow_read(room):
            reading.set()
            await release.wait()
            return before  # what the room was when the read began

        rig.rooms.members = slow_read
        tick = asyncio.create_task(rig.registry._tick(meeting))
        await reading.wait()
        rig.rooms.members = real
        assert await rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "added"  # joins meanwhile
        release.set()
        await tick
        assert [p.state for p in meeting.people] == ["in", "in", "in"]
    finally:
        await rig.registry.stop()


async def test_discard_forgets_a_meeting_that_never_opened(rig):
    """The call couldn't become a meeting: whoever was rung is hung up, and nothing is recorded or posted."""
    meeting = rig.create()
    assert await rig.registry.ring(meeting, HOST, by="Sam Lee", user_id=5, direct=True) == "added"
    host = meeting.people[1]
    assert (rig.store / f"{UUID}.meeting.enc").exists()
    await rig.registry.discard(UUID)
    assert host.channel in rig.rooms.hung_up and CHANNEL not in rig.rooms.hung_up  # the caller stays with Keeva
    assert UUID not in rig.registry.meetings and not (rig.store / f"{UUID}.meeting.enc").exists()
    assert rig.backend.ingested == [] and rig.backend.live == []
    assert await rig.registry.ring(meeting, GUEST, by="Sam Lee", user_id=5, direct=False) == "ended"
    await rig.registry.discard(UUID)  # twice is nothing


async def test_discard_stops_the_presser_ringing(rig):
    """The call gives up on becoming a meeting while the presser's phone rings (a direct ring, awaited by the call's
    own task): it stops, that task hears "ended", and no state file is left behind."""
    meeting = rig.create()
    rig.rooms.ring_gate = asyncio.Event()
    ringing = asyncio.create_task(rig.registry.ring(meeting, HOST, by="Sam Lee", user_id=5, direct=True))
    await until(lambda: rig.rooms.rung)
    host = meeting.people[1]
    await rig.registry.discard(UUID)
    assert await asyncio.wait_for(ringing, 2) == "ended" and not ringing.cancelled()  # the asker carries on
    assert rig.rooms.cancelled == [host.channel] and host.channel in rig.rooms.hung_up and host.state == "no_answer"
    await asyncio.sleep(0.05)
    assert list(rig.store.iterdir()) == []
    rig.registry._save(meeting)  # anything still holding it (a ring stopped late) can't bring its file back
    assert list(rig.store.iterdir()) == []

    # Answered (on an Asterisk without [keevah-meeting], it never reaches the consult): the leg is hung up.
    meeting = rig.create()
    rig.rooms.ring_gate, rig.rooms.reaches_consult = None, False
    ringing = asyncio.create_task(rig.registry.ring(meeting, HOST, by="Sam Lee", user_id=5, direct=True))
    await until(lambda: len(rig.rooms.rung) == 2)
    host = meeting.people[1]
    await asyncio.sleep(0.05)  # it answered: waiting for its leg to reach the consult
    await rig.registry.discard(UUID)
    assert await asyncio.wait_for(ringing, 2) == "ended"
    await until(lambda: host.channel in rig.rooms.hung_up)
    assert host.channel not in rig.rooms.cancelled
    await asyncio.sleep(0.05)
    assert list(rig.store.iterdir()) == []
    assert rig.backend.ingested == [] and rig.backend.live == []


# ------------------------------------------------------------------ the record


async def test_ingest_waits_for_the_call_payload(rig):
    await rig.open()
    assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
    await asyncio.sleep(0.1)
    assert rig.backend.ingested == []  # the call's own record (transcript, summary) comes after its summary
    rig.registry.call_finished(UUID, call_payload(ai_summary="Disputed invoice."))
    await until(lambda: rig.backend.ingested)
    ((_, payload),) = rig.backend.ingested
    assert payload["transcripts"] == call_payload()["transcripts"] and payload["ai_summary"] == "Disputed invoice."
    assert payload["kind"] == "meeting" and payload["meeting"]["end_reason"] == "ended"
    assert payload["end_reason"] == "meeting" and payload["meeting"]["via"] == "dashboard"
    assert_valid_ingest(payload)


async def test_a_call_record_that_never_comes_is_stored_without_it(rig, monkeypatch):
    monkeypatch.setattr(meetings_module, "PAYLOAD_EXTRA_SECONDS", 0)
    await rig.open()
    assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
    await until(lambda: rig.backend.ingested)  # summary_timeout (0.3 s here) and no more
    ((_, payload),) = rig.backend.ingested
    assert payload["caller_id"] == "unknown" and payload["disposition"] == "completed"
    assert payload["end_reason"] == "meeting" and payload["call_uuid"] == UUID and payload["kind"] == "meeting"
    assert_valid_ingest(payload)


async def test_failed_ingest_is_dead_lettered(tmp_path):
    rig = Rig(tmp_path, backend=FakeBackend(ingest_ok=False))
    try:
        await rig.open()
        rig.registry.call_finished(UUID, call_payload())
        assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
        letter = tmp_path / "failed_ingest" / f"{UUID}.json.enc"
        await until(lambda: letter.exists() and not (rig.store / f"{UUID}.meeting.enc").exists())
        sealed = json.loads(decrypt_value(letter.read_text(encoding="utf-8")))
        assert sealed["tenant_id"] == 7 and sealed["payload"]["kind"] == "meeting"
        assert sealed["payload"]["transcripts"] == call_payload()["transcripts"]
        if os.name == "posix":
            assert stat.S_IMODE(letter.stat().st_mode) == 0o600
        assert rig.backend.live[-1]["status"] == "ended"  # the card clears even so

        class Client:  # scripts/replay_failed_ingest.py sends it again later
            def __init__(self):
                self.sent = []

            async def ingest(self, tenant_id, payload):
                self.sent.append((tenant_id, payload))
                return True

        client = Client()
        assert await replay(tmp_path / "failed_ingest", client) == (1, 0)
        assert client.sent[0][1]["meeting"]["end_reason"] == "ended"
    finally:
        await rig.registry.stop()


async def test_the_record_is_valid_whatever_was_said(rig):
    """Numbers only when they're numbers, a label for everyone, and someone still ringing at the end is no answer."""
    meeting = rig.registry.create(context(caller_id="unknown"), asked_by="Sam Lee", user_id=5,
                                  brief={**BRIEF, "caller_name": None, "number": None}, settings=SETTINGS)
    assert meeting.people[0].label == "Caller"
    meeting.people.append(Person(id="0123abcd", label="050 123 4567", kind="outside", dial="90501234567",
                                 number="+971501234567", channel="leg-1", state="ringing", added_by="Sam Lee"))
    meeting.people.append(Person(id="4567cdef", label="Billing", kind="department", dial="1003", number="1003",
                                 channel="leg-2", state="declined", added_by="Sam Lee"))
    meeting.ended_at, meeting.end_reason, meeting.ended_by = meeting.started_at + timedelta(minutes=3), "ended", "Sam"
    record = meeting.record()
    assert [(p["label"], p["number"], p["outcome"]) for p in record["people"]] == [
        ("Caller", None, "no_answer"), ("050 123 4567", "+971501234567", "no_answer"), ("Billing", "1003", "declined")]
    assert_valid_ingest({**call_payload(), "kind": "meeting", "meeting": record})
    named = rig.registry.create(context(caller_id="+15550001111", caller_name="ACME RECEPTION",
                                        call_uuid="5f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"),
                                asked_by="x" * 200, user_id=None, brief={}, settings={})
    assert named.people[0].label == "ACME RECEPTION" and named.people[0].number == "+15550001111"
    assert len(named.asked_by) == 80


# ------------------------------------------------------------------ the summary of a meeting with notes (#57)


def with_notes(meeting, *lines):
    """What Keeva heard in the room, kept when her notes ended (MeetingRegistry._notes_ended)."""
    meeting.notes, meeting.notes_started_at, meeting.notes_ended_reason = True, meeting.started_at, "meeting_ended"
    meeting.notes_transcript.extend(("Room", line) for line in lines)


class Summariser:
    def __init__(self, notes=None, error=None):
        self.calls, self.notes, self.error = [], notes, error

    async def __call__(self, transcript, people, config):
        self.calls.append((transcript, people, config))
        if self.error:
            raise self.error
        return self.notes


async def test_a_meeting_with_notes_ingests_a_summary_and_action_items(tmp_path):
    from telephony.summary import Notes

    summariser = Summariser(Notes("Refund agreed for invoice 4401.", ["Ahmed: refund invoice 4401"]))
    rig = Rig(tmp_path, summarizer=summariser)
    meeting = await rig.open()
    with_notes(meeting, "Ahmed, can you refund it?", "Yes, I will.")
    assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
    rig.registry.call_finished(UUID, call_payload(ai_summary="Caller asked about an invoice."))
    await until(lambda: rig.backend.ingested)
    ((_, payload),) = rig.backend.ingested
    assert payload["ai_summary"] == "Refund agreed for invoice 4401."
    assert payload["action_items"] == ["Ahmed: refund invoice 4401"]
    assert payload["transcripts"][0] == call_payload()["transcripts"][0]
    assert [t["text"] for t in payload["transcripts"][1:]] == ["Ahmed, can you refund it?", "Yes, I will."]
    assert all(t["speaker"] == "caller" and t["timestamp_ms"] >= 0 for t in payload["transcripts"])
    ((transcript, people, _),) = summariser.calls
    assert transcript == [("Caller", "It's about invoice 4401."), ("Room", "Ahmed, can you refund it?"),
                          ("Room", "Yes, I will.")]
    assert [p["label"] for p in people] == ["John Doe", "Sam Lee"]  # who joined; Keeva isn't an attendee
    assert payload["meeting"]["notes"] is True
    assert_valid_ingest(payload)


async def test_a_meeting_without_notes_ingests_as_before(tmp_path):
    summariser = Summariser(error=AssertionError("no notes: nothing to summarise"))
    rig = Rig(tmp_path, summarizer=summariser)
    await rig.open()
    assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
    rig.registry.call_finished(UUID, call_payload(ai_summary="Disputed invoice."))
    await until(lambda: rig.backend.ingested)
    ((_, payload),) = rig.backend.ingested
    assert summariser.calls == []
    assert payload["ai_summary"] == "Disputed invoice." and "action_items" not in payload
    assert payload["transcripts"] == call_payload()["transcripts"] and payload["meeting"]["notes"] is False
    assert_valid_ingest(payload)


async def test_summary_failure_still_ingests_the_row(tmp_path, caplog):
    rig = Rig(tmp_path, summarizer=Summariser(error=RuntimeError("model down")))
    meeting = await rig.open()
    with_notes(meeting, "We agreed to refund it.")
    assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
    rig.registry.call_finished(UUID, call_payload(ai_summary="x"))
    with caplog.at_level(logging.ERROR):
        await until(lambda: rig.backend.ingested)
    ((_, payload),) = rig.backend.ingested
    assert payload["ai_summary"] == "x" and not payload.get("action_items")  # the call's own survives
    assert [t["text"] for t in payload["transcripts"]][-1] == "We agreed to refund it."  # the notes are kept
    assert f"Call {UUID}: the meeting's summary failed; its record is stored without one" in caplog.text
    assert_valid_ingest(payload)


async def test_malformed_call_transcript_still_ingests_the_row(tmp_path, caplog):
    from telephony.summary import Notes

    rig = Rig(tmp_path, summarizer=Summariser(Notes("Refunded.", [])))
    meeting = await rig.open()
    with_notes(meeting, "We agreed to refund it.")
    assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
    odd = [{"text": "no speaker", "timestamp_ms": 5}, {"speaker": "ai", "text": 7, "timestamp_ms": 6}, "junk"]
    rig.registry.call_finished(UUID, call_payload(transcripts=odd))
    with caplog.at_level(logging.ERROR):
        await until(lambda: rig.backend.ingested)
    ((_, payload),) = rig.backend.ingested
    assert payload["kind"] == "meeting" and payload["ai_summary"] == "Refunded."
    assert payload["transcripts"][:3] == odd and payload["transcripts"][3]["text"] == "We agreed to refund it."
    ((transcript, _, _),) = rig.registry.meeting_summarizer.calls
    assert transcript == [("Caller", "no speaker"), ("Room", "We agreed to refund it.")]


async def test_notes_that_cannot_be_merged_leave_the_record_as_it_was(tmp_path, caplog):
    rig = Rig(tmp_path, summarizer=Summariser(error=AssertionError("not reached")))
    meeting = await rig.open()
    with_notes(meeting)
    meeting.notes_transcript.append(("Room",))  # not a (speaker, text) pair: unpacking it fails
    assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
    rig.registry.call_finished(UUID, call_payload(ai_summary="x"))
    with caplog.at_level(logging.ERROR):
        await until(lambda: rig.backend.ingested)
    ((_, payload),) = rig.backend.ingested
    assert payload["transcripts"] == call_payload()["transcripts"] and payload["ai_summary"] == "x"
    assert f"Call {UUID}: adding the meeting's notes failed; its record is stored without them" in caplog.text


async def test_a_hung_config_fetch_cannot_hold_the_record_up(tmp_path):
    class Hung(FakeBackend):
        async def get_config(self, tenant_id, caller=None):
            await asyncio.Event().wait()

    rig = Rig(tmp_path, backend=Hung(), summarizer=Summariser(error=AssertionError("not reached")))
    meeting = await rig.open()
    with_notes(meeting, "We agreed to refund it.")
    assert await rig.registry.end(UUID, by="Sam Lee") == "ended"
    rig.registry.call_finished(UUID, call_payload())
    await asyncio.wait_for(until(lambda: rig.backend.ingested), 5)  # FAST's summary_timeout is 0.3 s
    assert rig.backend.ingested[0][1]["transcripts"][-1]["text"] == "We agreed to refund it."


async def test_the_notes_transcript_survives_a_restart(tmp_path):
    from telephony.summary import Notes

    first = Rig(tmp_path)
    meeting = await first.open()
    with_notes(meeting, "We agreed to refund it.")
    first.registry._save(meeting)
    first.registry.call_finished(UUID, call_payload())
    await first.registry.stop()
    second = Rig(tmp_path, rooms=first.rooms, poll=60, summarizer=Summariser(Notes("Refunded.", [])))
    try:
        assert await second.registry.resume() == 1
        assert second.registry.meetings[UUID].notes_transcript == [("Room", "We agreed to refund it.")]
        assert await second.registry.end(UUID, by="Sam Lee") == "ended"
        await until(lambda: second.backend.ingested)
        assert second.backend.ingested[0][1]["ai_summary"] == "Refunded."
    finally:
        await second.registry.stop()


# ------------------------------------------------------------------ the state file and restarts


async def test_state_file_holds_no_api_key(rig):
    meeting = await rig.open()
    path = rig.store / f"{UUID}.meeting.enc"
    text = decrypt_value(path.read_text(encoding="utf-8"))
    assert "gemini_api_key" not in text and SETTINGS["gemini_api_key"] not in text
    assert json.loads(text)["settings"] == {"tenant_name": "Acme", "receptionist_name": "Keeva"}
    assert meeting.settings["gemini_api_key"] == SETTINGS["gemini_api_key"]  # kept in memory for the legs
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert sorted(p.name for p in rig.store.iterdir()) == [path.name]  # written beside it, then moved in place
    rig.registry.call_finished(UUID, call_payload())
    assert saved_state(rig)["call_payload"]["transcripts"] == call_payload()["transcripts"]


async def test_resume_after_restart(tmp_path):
    """Review Focus 5: the telephony service restarts mid-meeting."""
    first = Rig(tmp_path)
    meeting = await first.open()
    assert await first.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "added"
    first.registry.call_finished(UUID, call_payload())
    await first.registry.stop()  # shutting down: the rooms carry on in Asterisk, the state file stays
    assert (first.store / f"{UUID}.meeting.enc").exists() and first.backend.ingested == []
    guest = meeting.people[2]

    # The room still has its three people: the meeting goes on, and Drop and End still work.
    second = Rig(tmp_path, rooms=first.rooms, poll=60)
    try:
        assert await second.registry.resume() == 1
        resumed = second.registry.meetings[UUID]
        assert [p.state for p in resumed.people] == ["in", "in", "in"] and resumed.opened
        assert resumed.people[0].joined_at == meeting.people[0].joined_at
        assert second.meeting_posts()  # the card is back
        assert await second.registry.drop(UUID, guest.id, by="Sam Lee", user_id=5) == "dropped"
        assert await second.registry.end(UUID, by="Sam Lee") == "ended"
        await until(lambda: second.backend.ingested)
        ((_, payload),) = second.backend.ingested
        assert payload["meeting"]["end_reason"] == "ended" and payload["transcripts"] == call_payload()["transcripts"]
        assert_valid_ingest(payload)
        await until(lambda: not (second.store / f"{UUID}.meeting.enc").exists())
    finally:
        await second.registry.stop()

    # The room emptied while the service was down: recorded once, as lost.
    first = Rig(tmp_path)
    await first.open()
    first.registry.call_finished(UUID, call_payload())
    await first.registry.stop()
    first.rooms.members_by_room[ROOM] = []
    (first.store / "garbage.meeting.enc").write_text("not a state file", encoding="utf-8")  # skipped, not fatal
    third = Rig(tmp_path, rooms=first.rooms)
    try:
        assert await third.registry.resume() == 0
        await until(lambda: third.backend.ingested)
        ((_, payload),) = third.backend.ingested
        assert payload["meeting"]["end_reason"] == "lost" and payload["kind"] == "meeting"
        assert payload["transcripts"] == call_payload()["transcripts"]
        assert_valid_ingest(payload)
        await until(lambda: not (third.store / f"{UUID}.meeting.enc").exists())
        assert (third.store / "garbage.meeting.enc").exists()
    finally:
        await third.registry.stop()


async def test_a_meeting_that_ended_before_the_restart_is_still_recorded(tmp_path):
    first = Rig(tmp_path, backend=FakeBackend())
    await first.open()
    assert await first.registry.end(UUID, by="Sam Lee") == "ended"  # its record waits for the call's...
    await first.registry.stop()  # ...when the service stops
    assert first.backend.ingested == []
    second = Rig(tmp_path, rooms=first.rooms)
    try:
        assert await second.registry.resume() == 0
        await until(lambda: second.backend.ingested)  # at once: the call's own record will never come now
        assert second.backend.ingested[0][1]["meeting"]["end_reason"] == "ended"
    finally:
        await second.registry.stop()


# ------------------------------------------------------------------ the meeting's consult in the telephony service


class MarkingAsterisk:
    def __init__(self):
        self.marked = []

    async def end_after_bridge(self, channel):
        self.marked.append(channel)
        return True


async def test_a_meeting_yes_marks_no_caller_channel():
    """A meeting leg has no caller channel to Bridge (it joins the room): /consult-result's yes sends no AMI action."""
    asterisk = MarkingAsterisk()
    service = TelephonyService(None, None, asterisk, None, timing=FAST)
    consult = service.open_consult(UUID, {**BRIEF, "meeting": {"asked_by": "Sam Lee"}}, ask_notes=False,
                                   settings={}, caller_channel="")
    joined = []
    consult.on_bridge = joined.append
    consult.settle(ConsultResult(ACCEPTED))
    assert await service.consult_result({"agi_arg_1": consult.consult_id}) == {"KEEVAH_CONSULT_RESULT": "accept"}
    assert joined == [ConsultResult(ACCEPTED)] and asterisk.marked == []


def test_a_state_file_round_trips():
    meeting = Meeting(call_uuid=UUID, tenant_id=7, room=ROOM, trunk="acme-pbx", asked_by="Sam Lee",
                      asked_by_user_id=5, started_at=datetime(2026, 12, 8, 10, 0), max_people=6, brief=BRIEF,
                      settings=SETTINGS)
    meeting.people.append(Person(id="0123abcd", label="Sam Lee", kind="staff", dial="1001", number="1001",
                                 channel="leg-1", state="in", added_by="Sam Lee", user_id=5,
                                 joined_at=datetime(2026, 12, 8, 10, 1)))
    meeting.ring_seconds = 40
    data = json.loads(json.dumps(meeting.to_dict()))
    again = Meeting.from_dict(json.loads(decrypt_value(encrypt_value(json.dumps(data)))))
    assert again.people == meeting.people and again.started_at == meeting.started_at
    assert "gemini_api_key" not in again.settings and again.brief == BRIEF and again.ring_seconds == 40
    older = Meeting.from_dict({k: v for k, v in data.items() if k != "ring_seconds"})  # a file from before it
    assert older.ring_seconds is None


# ------------------------------------------------------------------ Keeva in the room (PR 2)


async def test_a_meeting_with_only_keeva_left_ends(rig):
    """Keeva is not a person to talk to: with one human left, the meeting is over."""
    meeting = await rig.open()
    rig.registry.call_finished(UUID, call_payload())
    caller, host = meeting.people
    keeva = Person(id="abcd1234", label="Keeva", kind="keeva", dial=None, number=None, channel="keeva-chan",
                   state="in")
    meeting.people.append(keeva)
    rig.rooms.members_by_room[ROOM] = [member(channel="PJSIP/1001-0000001", uniqueid=caller.channel),
                                       member(channel="Local/keeva", uniqueid=keeva.channel)]
    await until(lambda: rig.backend.ingested)
    assert meeting.end_reason == "last_left" and host.state == "left"


async def test_keeva_does_not_count_toward_the_people_limit(rig):
    meeting = await rig.open(max_people=3)  # the caller and the presser are in
    meeting.people.append(Person(id="abcd1234", label="Keeva", kind="keeva", dial=None, number=None,
                                 channel="keeva-chan", state="in"))
    assert await rig.registry.add(UUID, GUEST, by="Sam Lee", user_id=5) == "added"  # the third person
    assert meeting.count("in", "ringing") == 3  # Keeva is not counted
    assert await rig.registry.add(UUID, Target("staff", "1003", "Mona"), by="Sam Lee", user_id=5) == "full"


async def test_create_saves_who_asked_and_whether_notes_were_asked_for_from_the_first_save(tmp_path):
    rig = Rig(tmp_path)
    rig.registry.create(context(), asked_by="Ana Diaz", user_id=None, brief=BRIEF, settings=SETTINGS, via="phone",
                        asked_by_extension="1023", notes_requested=True)
    state = saved_state(rig)
    assert (state["via"], state["asked_by_extension"], state["notes_requested"]) == ("phone", "1023", True)


async def test_a_notes_request_pending_at_a_restart_is_forgotten(tmp_path):
    first = Rig(tmp_path)
    meeting = await first.open()
    meeting.notes_requested, meeting.notice_missed = True, True  # notes_on still under way when the service stopped
    first.registry._save(meeting)
    await first.registry.stop()
    second = Rig(tmp_path, rooms=first.rooms, poll=60)
    try:
        assert await second.registry.resume() == 1
        resumed = second.registry.meetings[UUID]
        assert resumed.notes_requested is False and resumed.notice_missed is False and resumed.notes is False
        assert saved_state(second)["notes_requested"] is False
    finally:
        await second.registry.stop()
