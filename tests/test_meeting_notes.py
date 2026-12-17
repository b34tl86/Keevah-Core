"""Meetings (#57), Keeva in the room: MeetingRegistry.notes_on puts her leg in the room, and NotesSession hears the
room's mix and stays silent unless someone says her name.

No PBX and no Gemini: FakeRooms plays Asterisk (tests/meeting_fakes.py), RoomBridge plays the Live session, and each
test plays the service's AudioSocket handler by popping the session's uuid and running it, as service.py does."""
import asyncio
import logging
import struct

import pytest

from telephony import meeting_notes
from telephony import meetings as meetings_module
from telephony.audiosocket import KIND_AUDIO
from telephony.gemini_audio_bridge import (
    INTERRUPTED,
    TURN_DONE,
    ToolCall,
    build_meeting_tools,
    build_system_instruction,
)
from telephony.meetings import MeetingRegistry, notes_seconds
from telephony.rooms import RoomError
from tests.meeting_fakes import FakeRooms
from tests.test_call_session import FAST, UUID, FakeBackend, FakeConsults, FakeWriter, assert_valid_ingest, until
from tests.test_meetings import BRIEF, HOST, SETTINGS, call_payload, context

VOICE = struct.pack("<h", 8000) * 4800  # 0.1 s of Gemini's 24 kHz voice: loud enough to show in what the room hears
NOTICE_PCM = struct.pack("<h", 6000) * 4800  # the meeting notice recording, as the backend makes it (24 kHz)
STAFF = [{"name": "Ahmed Saleh", "extension": "1002", "department": "billing"},
         {"name": "Sara Khan", "extension": "1003"}]
CONFIG = {"meetings_enabled": True, "meetings_notes_minutes": 60, "receptionist_name": "Keeva", "tenant_name": "Acme",
          "staff_directory": STAFF, "department_extensions": {"customer_service": "2000"},
          "noise_reduction": False}


class RoomBridge:
    """Plays the notes session's Gemini Live bridge (mark_turns): the room's words arrive as input transcription
    (room_says), her voice as audio chunks (she_says), the end of each of Gemini's turns as TURN_DONE (turn_done) or
    INTERRUPTED (interrupted), and each tool call carries the number of turns ended before it, as the bridge stamps it.
    The real bridge, with Gemini's own events, is in test_a_spoken_answer_to_a_barge_in_survives_the_late_turn_complete."""

    def __init__(self):
        self.audio_out: asyncio.Queue = asyncio.Queue()
        self.tool_calls: asyncio.Queue = asyncio.Queue()
        self.sent_audio, self.tool_results, self.notes = [], [], []
        self.transcripts: list[dict] = []
        self.caller_heard_at = 0.0
        self.greeted = None
        self.closed = False
        self.turn_ends: list[int] = []

    async def connect(self, greet=True):
        self.greeted = greet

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

    def room_says(self, text):
        self.transcripts.append({"speaker": "caller", "text": text, "timestamp_ms": 0})

    def she_says(self):
        self.transcripts.append({"speaker": "ai", "text": "something she said", "timestamp_ms": 0})
        self.audio_out.put_nowait(VOICE)

    def _turn_ends(self, sentinel):
        self.turn_ends.append(len("\n".join(t["text"] for t in self.transcripts if t["speaker"] == "caller" and t["text"])))
        self.audio_out.put_nowait(sentinel)

    def turn_done(self):
        """Gemini's turn_complete, with or without a reply before it."""
        self._turn_ends(TURN_DONE)

    def interrupted(self):
        self._turn_ends(INTERRUPTED)

    def tool(self, tool_name, *, turn=None, **args):
        """A tool call from Gemini's current turn (or `turn`: the number of turns ended before it)."""
        self.tool_calls.put_nowait(ToolCall(id=f"id-{tool_name}", name=tool_name, args=args,
                                            turn=len(self.turn_ends) if turn is None else turn))


class ConfigBackend(FakeBackend):
    def __init__(self, config=None):
        super().__init__()
        self.config = dict(CONFIG) if config is None else config
        self.config_asks = 0

    async def get_config(self, tenant_id, caller=None):
        self.config_asks += 1
        return self.config


def heard_from(writer: FakeWriter, mark: int = 0) -> bool:
    """Whether anything but silence went out on Keeva's leg after byte `mark`."""
    tail = FakeWriter()
    tail.data = writer.data[mark:]
    return any(kind == KIND_AUDIO and any(payload) for kind, payload in tail.frames())


class NotesRig:
    def __init__(self, tmp_path, *, config=None, record_notice=True, bridge_factory=None):
        from backend.services import ai_notice

        self.consults = FakeConsults()
        self.rooms = FakeRooms()
        self.rooms.consults = self.consults
        self.backend = ConfigBackend(config)
        notices = tmp_path / "notices"
        notices.mkdir()
        if record_notice:
            key = ai_notice.meeting_notice_key("Aoede", "m")
            (notices / f"{key}.pcm").write_bytes(NOTICE_PCM)
            self.backend.config.setdefault("meeting_notice_key", key)
        self.bridges: list[RoomBridge] = []
        self.configs: list[dict] = []

        def notes_bridge(config):
            self.configs.append(config)
            bridge = bridge_factory(config) if bridge_factory else RoomBridge()
            self.bridges.append(bridge)
            return bridge

        self.registry = MeetingRegistry(self.rooms, self.consults, self.backend, timing=FAST, store_dir=tmp_path / "m",
                                        poll_seconds=0.01, dead_letter_dir=tmp_path / "failed", notice_dir=notices,
                                        notes_bridge=notes_bridge)
        self.legs: list[tuple[asyncio.StreamReader, FakeWriter, asyncio.Task]] = []

    async def open(self, *, notes_requested=False):
        meeting = self.registry.create(context(), asked_by="Sam Lee", user_id=5, brief=BRIEF, settings=SETTINGS)
        meeting.notes_requested = notes_requested
        assert await self.registry.ring(meeting, HOST, by="Sam Lee", user_id=5, direct=True) == "added"
        assert await self.registry.admit_caller(meeting) is True
        return meeting

    def connect_leg(self) -> tuple[FakeWriter, asyncio.Task]:
        """Asterisk's AudioSocket for Keeva's leg reaching the service, which hands it to its session (one-shot)."""
        notes_uuid = next(iter(self.registry.notes))
        session = self.registry.notes.pop(notes_uuid)
        reader, writer = asyncio.StreamReader(), FakeWriter()
        task = asyncio.create_task(session.run(reader, writer))
        self.legs.append((reader, writer, task))
        return writer, task

    async def notes_on(self, *, connect=True) -> str:
        on = asyncio.create_task(self.registry.notes_on(UUID, by="Sam Lee"))
        if connect:
            await until(lambda: self.registry.notes or on.done())
            if self.registry.notes:
                self.connect_leg()
        return await on

    def keeva(self, meeting):
        return next(p for p in reversed(meeting.people) if p.kind == "keeva")


@pytest.fixture(autouse=True)
def quick_turns(monkeypatch):
    """The gate's trail timings: the real quiet before the next turn begins (0.4 s, so words a test adds straight after
    a turn ended are well inside it even under load), the longest trail shortened."""
    monkeypatch.setattr(meeting_notes, "TRAIL_QUIET_SECONDS", 0.4)
    monkeypatch.setattr(meeting_notes, "TRAIL_MAX_SECONDS", 1.5)


def turn_closed(session) -> bool:
    """The turn Gemini last ended is over, its late words in: the next one has begun."""
    session._follow_room()
    return session._starts[-1] is not None


@pytest.fixture
async def rig(tmp_path):
    rig = NotesRig(tmp_path)
    yield rig
    await rig.registry.stop()
    for _, _, task in rig.legs:
        task.cancel()


async def started(rig, *, notes_requested=True):
    """A meeting with Keeva taking notes. She always plays the notice recording as she joins (whether or not notes
    were asked for at the start), which is played out before the test begins."""
    meeting = await rig.open(notes_requested=notes_requested)
    assert await rig.notes_on() == "started"
    bridge = rig.bridges[-1]
    session = meeting.notes_session
    _, writer, task = rig.legs[-1]
    await until(lambda: heard_from(writer))  # the notice
    await until(lambda: not session.speaks_now() and not session._outbuf and not session._notice)
    await until(lambda: turn_closed(session))
    return meeting, session, bridge, writer, task


async def settled(bridge, session):
    """Everything queued on the bridge has reached the session, and the pacer has had time to send it."""
    await until(lambda: bridge.audio_out.empty())
    await asyncio.sleep(0.05)
    await until(lambda: not session._outbuf)


# ------------------------------------------------------------------ the gate


async def test_she_is_silent_when_no_one_says_her_name(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    mark = len(writer.data)
    bridge.room_says("Let's look at the budget for March.")
    assert not session.speaks_now()
    bridge.she_says()  # Gemini answering the room anyway: dropped, not queued
    bridge.turn_done()
    await settled(bridge, session)
    assert not heard_from(writer, mark)


async def test_she_speaks_when_addressed_by_name(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    mark = len(writer.data)
    bridge.room_says("keeva, are you still there?")
    assert session.speaks_now()
    bridge.she_says()
    await until(lambda: heard_from(writer, mark))


async def test_a_name_in_an_earlier_turn_does_not_open_the_gate(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("Keeva, are you still there?")
    bridge.she_says()
    bridge.turn_done()  # her answer is over, and with it the turn that named her
    await settled(bridge, session)
    await until(lambda: turn_closed(session))
    mark = len(writer.data)
    bridge.room_says("Right, back to the budget.")
    assert not session.speaks_now()
    bridge.she_says()
    bridge.turn_done()
    await settled(bridge, session)
    assert not heard_from(writer, mark)


@pytest.mark.parametrize("said", ["Kee, can you hear me?", "The Keevah dashboard shows it.", "Keevas everywhere",
                                  "unkeeva", "K e e v a"])
async def test_a_partial_name_or_her_name_inside_another_word_keeps_her_silent(rig, said):
    meeting, session, bridge, writer, _ = await started(rig)
    mark = len(writer.data)
    bridge.room_says(said)
    assert not session.speaks_now()
    bridge.she_says()
    bridge.turn_done()
    await settled(bridge, session)
    assert not heard_from(writer, mark)


async def test_an_empty_transcript_keeps_her_silent(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    mark = len(writer.data)
    assert not session.speaks_now()
    bridge.she_says()  # Gemini speaking with nothing heard at all
    await settled(bridge, session)
    bridge.room_says("   ")
    bridge.she_says()
    bridge.turn_done()
    await settled(bridge, session)
    assert not heard_from(writer, mark)


async def test_her_name_transcribed_after_her_reply_ended_opens_nothing_later(rig):
    """The room's transcription can trail Gemini's reply: a name arriving just after a reply ended belongs to that
    turn, not to the chatter after it."""
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("so the figures for")  # chatter; Gemini answers it, and the answer is dropped
    bridge.she_says()
    bridge.turn_done()
    await until(lambda: bridge.audio_out.empty())  # her dropped reply has just ended
    bridge.room_says("Are you still there, Keeva?")  # ...whose end is transcribed only now
    assert not session.speaks_now()
    await asyncio.sleep(getattr(meeting_notes, "TRAIL_QUIET_SECONDS", 0.4) + 0.3)  # the room goes quiet
    mark = len(writer.data)
    bridge.room_says("Back to the budget.")
    assert not session.speaks_now()
    bridge.she_says()
    bridge.turn_done()
    await settled(bridge, session)
    assert not heard_from(writer, mark)


async def test_a_tool_call_from_chatter_after_a_late_name_is_refused(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("so the figures for")
    bridge.she_says()
    bridge.turn_done()
    await until(lambda: bridge.audio_out.empty())  # her dropped reply has just ended
    bridge.room_says("Are you still there, Keeva?")
    assert not session.speaks_now()
    await asyncio.sleep(getattr(meeting_notes, "TRAIL_QUIET_SECONDS", 0.4) + 0.3)  # the room goes quiet
    bridge.room_says("We should add Ahmed Saleh.")
    bridge.tool("add_person", name="Ahmed Saleh")
    await until(lambda: bridge.tool_results, timeout=3)
    assert bridge.tool_results[0][1]["ok"] is False
    assert not [r for r in rig.rooms.rung if r["dial"] == "1002"]


async def test_a_barge_in_that_names_her_is_answered(rig):
    """INTERRUPTED: the room spoke over her reply, so what is transcribed next is a new turn, heard whole."""
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("so the figures for")
    bridge.she_says()  # Gemini answering the chatter (dropped)...
    bridge.interrupted()  # ...cut off by someone speaking
    await until(lambda: bridge.audio_out.empty() and not session._in_reply)
    bridge.room_says("Keeva, add Ahmed Saleh.")
    assert session.speaks_now()
    bridge.tool("add_person", name="Ahmed Saleh")
    await until(lambda: bridge.tool_results, timeout=3)
    assert bridge.tool_results[0][1]["ok"] is True and rig.rooms.rung[-1]["dial"] == "1002"
    mark = len(writer.data)
    bridge.she_says()
    await until(lambda: heard_from(writer, mark))


async def test_a_named_request_soon_after_a_dropped_reply_is_answered(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("so the figures for")
    bridge.she_says()
    bridge.turn_done()  # her dropped reply ends; the room pauses, then someone asks her
    await until(lambda: bridge.audio_out.empty())
    await asyncio.sleep(meeting_notes.TRAIL_QUIET_SECONDS + 0.2)
    bridge.room_says("Keeva, who is here?")
    assert session.speaks_now()
    mark = len(writer.data)
    bridge.she_says()
    await until(lambda: heard_from(writer, mark))


async def test_a_named_request_right_after_an_empty_turn_is_answered(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("Okay, that's settled.")
    bridge.turn_done()  # Gemini kept quiet: an empty turn
    await until(lambda: bridge.audio_out.empty())
    await asyncio.sleep(meeting_notes.TRAIL_QUIET_SECONDS + 0.2)  # the natural pause before the next speaker
    bridge.room_says("Keeva, who is here?")
    assert session.speaks_now()
    bridge.tool("who_is_here")
    await until(lambda: bridge.tool_results)
    assert bridge.tool_results[0][1]["ok"] is True
    mark = len(writer.data)
    bridge.she_says()
    await until(lambda: heard_from(writer, mark))


async def test_a_turn_that_only_mentioned_her_ends_at_its_turn_complete(rig):
    """Her name said about her, not to her: Gemini rightly keeps quiet (a turn_complete with no audio), the turn is
    over there and then, and no reply to the chatter after it is heard, however long after."""
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("Keeva's notes are on, by the way.")
    assert session.speaks_now()
    bridge.turn_done()  # an empty turn
    await until(lambda: bridge.audio_out.empty())
    assert not session.speaks_now()  # at once: no grace
    mark = len(writer.data)
    bridge.room_says("So, the budget.")  # straight on: still the mention's turn, which is over
    assert not session.speaks_now()
    bridge.she_says()
    bridge.turn_done()
    await settled(bridge, session)
    await asyncio.sleep(meeting_notes.TRAIL_QUIET_SECONDS + 0.2)  # a pause: the next turn begins
    bridge.room_says("And the forecast.")
    assert not session.speaks_now()
    bridge.she_says()
    bridge.turn_done()
    await settled(bridge, session)
    assert not heard_from(writer, mark)


async def test_a_request_answered_by_a_tool_call_alone_runs_it_when_the_turn_complete_comes_first(rig):
    """Gemini calls the tool in the request's turn, but the session reads that turn's turn_complete first (they come
    on separate queues), and chatter has begun the next turn by the time the call is looked at."""
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("Keeva, add Ahmed Saleh.")
    its_turn = len(bridge.turn_ends)  # Gemini's tool call in this turn...
    bridge.turn_done()  # ...whose turn_complete, with no audio, reaches the session first
    await until(lambda: bridge.audio_out.empty())
    await asyncio.sleep(meeting_notes.TRAIL_QUIET_SECONDS + 0.2)
    bridge.room_says("Meanwhile, the budget.")
    await until(lambda: turn_closed(session))
    bridge.tool("add_person", turn=its_turn, name="Ahmed Saleh")
    await until(lambda: bridge.tool_results, timeout=3)
    assert bridge.tool_results[0][1]["ok"] is True and rig.rooms.rung[-1]["dial"] == "1002"
    mark = len(writer.data)
    bridge.she_says()  # her answer to the tool's result
    await until(lambda: heard_from(writer, mark))


async def test_a_request_answered_by_a_tool_call_alone_runs_it_when_the_tool_call_comes_first(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("Keeva, add Ahmed Saleh.")
    bridge.tool("add_person", name="Ahmed Saleh")
    await until(lambda: [r for r in rig.rooms.rung if r["dial"] == "1002"])  # the tool is running
    bridge.turn_done()  # then the turn's turn_complete, without audio
    await until(lambda: bridge.tool_results, timeout=3)
    assert bridge.tool_results[0][1]["ok"] is True
    mark = len(writer.data)
    bridge.she_says()
    await until(lambda: heard_from(writer, mark))


async def test_a_tool_call_from_chatter_is_judged_by_its_own_turn_not_a_later_one_that_names_her(rig):
    """A tool call Gemini made for chatter reaches the session only after someone has asked her something: it is
    still refused, as its own turn never said her name."""
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("We should add Ahmed Saleh at some point.")
    its_turn = len(bridge.turn_ends)
    bridge.turn_done()
    await until(lambda: bridge.audio_out.empty())
    await asyncio.sleep(meeting_notes.TRAIL_QUIET_SECONDS + 0.2)
    bridge.room_says("Keeva, who is here?")
    assert session.speaks_now()
    bridge.tool("add_person", turn=its_turn, name="Ahmed Saleh")
    await until(lambda: bridge.tool_results, timeout=3)
    assert bridge.tool_results[0][1]["ok"] is False
    assert not [r for r in rig.rooms.rung if r["dial"] == "1002"]


async def test_a_spoken_answer_to_a_barge_in_survives_the_late_turn_complete(tmp_path):
    """Gemini's own events through the real bridge, built as the service builds it: someone speaks over a reply to
    chatter and asks her; Gemini sends interrupted, then the interrupted turn's own turn_complete (no audio), then
    her answer. The answer is heard; the chatter after its turn_complete, and Gemini's reply to it, are not."""
    from google.genai import types

    from telephony.server import build_service
    from tests.test_gemini_bridge import FakeSession, audio_msg, connector_for, content_msg

    def said(text):
        return content_msg(input_transcription=types.Transcription(text=text))

    steps = [asyncio.Event() for _ in range(4)]
    live = FakeSession([[
        steps[0], said("so the figures for"), audio_msg(VOICE),  # chatter, and Gemini's reply to it (dropped)
        content_msg(interrupted=True),  # someone speaks over it...
        steps[1], said(" Keeva, who is here?"),  # ...and asks her
        content_msg(turn_complete=True),  # the interrupted turn's own turn_complete, after the barge-in's words
        steps[2], audio_msg(VOICE), content_msg(generation_complete=True), content_msg(turn_complete=True),  # her answer
        steps[3], said(" Back to the budget."), audio_msg(VOICE), content_msg(generation_complete=True),
        content_msg(turn_complete=True),
    ]])
    service = build_service()

    def real_bridge(config):
        bridge = service.meetings.notes_bridge({**config, "gemini_api_key": "k"})
        bridge._connect = connector_for(live)
        return bridge

    rig = NotesRig(tmp_path, bridge_factory=real_bridge)
    try:
        meeting = await rig.open(notes_requested=False)  # she plays the notice recording; Gemini says nothing yet
        assert await rig.notes_on() == "started"
        session = meeting.notes_session
        _, writer, _ = rig.legs[-1]
        await until(lambda: not session._notice and not session._outbuf)
        mark = len(writer.data)
        steps[0].set()
        await until(lambda: len(session._starts) == 2)  # the interruption has reached the session
        steps[1].set()
        await until(lambda: "who is here" in session._room_text())
        await asyncio.sleep(0.1)  # the late turn_complete has reached the session too
        assert session.speaks_now()
        steps[2].set()
        await until(lambda: heard_from(writer, mark), timeout=3)
        await until(lambda: len(session._starts) == 3 and not session._outbuf)
        await asyncio.sleep(meeting_notes.TRAIL_QUIET_SECONDS + 0.2)  # a pause, then chatter
        mark = len(writer.data)
        steps[3].set()
        await until(lambda: "budget" in session._room_text())
        await until(lambda: len(session._starts) == 4)
        await asyncio.sleep(0.1)
        assert not heard_from(writer, mark)
    finally:
        await rig.registry.stop()
        for _, _, task in rig.legs:
            task.cancel()


async def test_a_tool_call_nobody_asked_her_for_by_name_does_nothing(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("We should add Ahmed Saleh to this.")
    bridge.tool("add_person", name="Ahmed Saleh")
    await until(lambda: bridge.tool_results)
    assert bridge.tool_results[0][1]["ok"] is False
    assert not [r for r in rig.rooms.rung if r["dial"] == "1002"]


# ------------------------------------------------------------------ the notice


async def test_notes_switched_on_mid_meeting_play_the_notice_to_everyone_in_the_room(rig):
    meeting = await rig.open(notes_requested=False)
    assert await rig.notes_on() == "started"
    _, writer, _ = rig.legs[-1]
    assert meeting.notes_requested  # from now on, everyone joining hears it as they join (Task 4's dialplan step)
    await until(lambda: heard_from(writer))  # the recording, played without anyone saying her name
    bridge = rig.bridges[-1]
    assert not [n for n in bridge.notes if "taking notes." in n]  # the notice is her line; nothing more is said


async def test_notes_asked_for_at_the_start_still_play_the_notice_when_she_joins(rig):
    """Final review I2: the dialplan's notice to each joiner is assumed, not checked (a join line without the AGI
    step, a recording that failed to load, an AudioSocket that never connected), so she always plays it herself."""
    meeting = await rig.open(notes_requested=True)
    assert meeting.notice_missed is False  # no joiner reported a missed notice
    assert await rig.notes_on() == "started"
    _, writer, _ = rig.legs[-1]
    await until(lambda: heard_from(writer))  # the recording, though everyone may have heard it as they joined
    assert not [n for n in rig.bridges[-1].notes if "taking notes." in n]


async def test_a_joiner_who_missed_the_notice_is_told_by_keeva(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    mark = len(writer.data)
    meeting.notice_missed = True  # the dialplan's notice step couldn't play the recording to someone joining
    await until(lambda: heard_from(writer, mark), timeout=3)
    assert meeting.notice_missed is False


async def test_a_missed_notice_before_notes_start_means_she_plays_it(rig):
    meeting = await rig.open(notes_requested=True)
    meeting.notice_missed = True
    assert await rig.notes_on() == "started"
    _, writer, _ = rig.legs[-1]
    await until(lambda: heard_from(writer))


# ------------------------------------------------------------------ her tools


async def test_add_person_adds_a_colleague(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("Keeva, add Ahmed Saleh please.")
    bridge.tool("add_person", name="ahmed saleh")
    await until(lambda: bridge.tool_results, timeout=3)
    name, result = bridge.tool_results[0]
    assert name == "add_person" and result["ok"] is True and "Ahmed Saleh" in result["say"]
    ahmed = next(p for p in meeting.people if p.label == "Ahmed Saleh")
    assert ahmed.state == "in" and ahmed.kind == "staff" and ahmed.added_by == "keeva (asked in the room)"
    assert rig.rooms.rung[-1]["dial"] == "1002"
    mark = len(writer.data)
    bridge.she_says()  # her answer to the tool's result
    await until(lambda: heard_from(writer, mark))


async def test_add_person_adds_a_department_by_its_spoken_name(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("Keeva, can you add customer service?")
    bridge.tool("add_person", name="Customer service")
    await until(lambda: bridge.tool_results, timeout=3)
    assert bridge.tool_results[0][1]["ok"] is True
    assert rig.rooms.rung[-1]["dial"] == "2000"
    assert next(p for p in meeting.people if p.dial == "2000").kind == "department"


async def test_add_person_refuses_a_phone_number(rig, caplog):
    caplog.set_level(logging.DEBUG)
    meeting, session, bridge, writer, _ = await started(rig)
    rung = len(rig.rooms.rung)
    bridge.room_says("Keeva, add 050 123 4567.")
    bridge.tool("add_person", name="050 123 4567")
    await until(lambda: bridge.tool_results)
    result = bridge.tool_results[0][1]
    assert result["ok"] is False and result["say"] == "Outside numbers can only be added from the dashboard."
    assert len(rig.rooms.rung) == rung
    assert "4567" not in caplog.text


async def test_add_person_says_so_for_a_name_that_isnt_listed(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    rung = len(rig.rooms.rung)
    bridge.room_says("Keeva, add Bob.")
    bridge.tool("add_person", name="Bob")
    await until(lambda: bridge.tool_results)
    assert bridge.tool_results[0][1]["ok"] is False and len(rig.rooms.rung) == rung


async def test_who_is_here_names_people_but_never_a_number(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("Keeva, who is here?")
    bridge.tool("who_is_here")
    await until(lambda: bridge.tool_results)
    said = bridge.tool_results[0][1]["say"]
    assert "Sam Lee" in said and "John Doe" in said
    assert "+1555" not in said and "Keeva" not in said  # never a number, and not herself


async def test_stop_notes_hangs_up_her_leg_and_the_meeting_continues(rig):
    meeting, session, bridge, writer, task = await started(rig)
    keeva = rig.keeva(meeting)
    bridge.room_says("Keeva, stop taking notes please.")
    bridge.tool("stop_notes")
    await until(lambda: bridge.tool_results)
    mark = len(writer.data)
    bridge.she_says()  # her goodbye
    bridge.turn_done()
    await asyncio.wait_for(task, 3)
    assert heard_from(writer, mark) and writer.closed and bridge.closed
    assert keeva.channel in rig.rooms.hung_up and keeva.state == "left"
    assert meeting.notes_ended_reason == "asked" and meeting.notes_session is None
    assert not meeting.notes_requested  # joiners from now on hear no notice
    await asyncio.sleep(0.05)
    assert meeting.ended_at is None and meeting.count("in") == 2  # the caller and Sam carry on
    assert await rig.notes_on() == "started"  # and notes can be switched on again


async def test_the_limit_says_goodbye_and_leaves(rig, monkeypatch):
    monkeypatch.setattr(meetings_module, "notes_seconds", lambda config: 1.0)
    meeting, session, bridge, writer, task = await started(rig)
    keeva = rig.keeva(meeting)
    await until(lambda: bridge.notes, timeout=3)  # no opening line: she played the notice as she joined
    assert "Goodbye" in bridge.notes[-1]
    mark = len(writer.data)
    bridge.she_says()  # her goodbye, let through though nobody said her name
    bridge.turn_done()
    await asyncio.wait_for(task, 3)
    assert heard_from(writer, mark)
    assert meeting.notes_ended_reason == "limit" and keeva.channel in rig.rooms.hung_up
    await asyncio.sleep(0.05)
    assert meeting.ended_at is None


async def test_a_reply_to_chatter_under_way_at_the_limit_is_not_heard_and_the_goodbye_is(rig, monkeypatch):
    monkeypatch.setattr(meetings_module, "notes_seconds", lambda config: 1.0)
    meeting, session, bridge, writer, task = await started(rig)
    bridge.room_says("Let's go over the figures.")
    bridge.she_says()  # Gemini answering the chatter (dropped), still under way when the limit comes
    await until(lambda: getattr(session, "_in_reply", True))
    await until(lambda: bridge.notes, timeout=3)  # no opening line: she played the notice as she joined
    assert "Goodbye" in bridge.notes[-1]
    mark = len(writer.data)
    bridge.she_says()  # more of that answer to the chatter
    await settled(bridge, session)
    assert not heard_from(writer, mark)
    bridge.turn_done()  # it ends; the goodbye is next
    bridge.she_says()
    await until(lambda: heard_from(writer, mark))
    bridge.turn_done()
    await asyncio.wait_for(task, 3)
    assert meeting.notes_ended_reason == "limit"


def test_the_notes_limit_is_kept_between_10_and_60_minutes():
    assert notes_seconds({"meetings_notes_minutes": 30}) == 30 * 60
    assert notes_seconds({"meetings_notes_minutes": 5}) == 10 * 60
    assert notes_seconds({"meetings_notes_minutes": 600}) == 60 * 60
    assert notes_seconds({}) == notes_seconds({"meetings_notes_minutes": "45"}) == 60 * 60
    assert notes_seconds({"meetings_notes_minutes": True}) == 60 * 60
    assert notes_seconds({"meetings_notes_minutes": 0}) == 4 * 60 * 60  # until the meeting ends, with a safety limit


# ------------------------------------------------------------------ her leg


async def test_a_leg_that_never_comes_up_marks_notes_failed_and_the_meeting_carries_on(rig):
    meeting = await rig.open()
    assert await rig.notes_on(connect=False) == "unavailable"  # her AudioSocket never reached the service
    keeva = rig.keeva(meeting)
    assert meeting.notes is True and meeting.notes_ended_reason == "failed" and meeting.notes_started_at is None
    assert keeva.channel in rig.rooms.hung_up and keeva.state in ("left", "failed")
    assert rig.registry.notes == {} and meeting.notes_session is None and not meeting.notes_requested
    await asyncio.sleep(0.05)
    assert meeting.ended_at is None and meeting.count("in") == 2


async def test_asterisk_refusing_her_leg_is_unavailable_and_the_meeting_carries_on(rig):
    meeting = await rig.open()
    rig.rooms.keeva_error = RoomError("Originate refused")
    assert await rig.notes_on() == "unavailable"
    assert meeting.notes_ended_reason == "failed" and rig.registry.notes == {}
    await asyncio.sleep(0.05)
    assert meeting.ended_at is None


async def test_notes_off_in_the_settings_refuses_notes_on(tmp_path):
    rig = NotesRig(tmp_path, config={**CONFIG, "meetings_enabled": False})
    try:
        meeting = await rig.open()
        assert await rig.notes_on() == "off"
        assert rig.rooms.keeva_added == [] and not meeting.notes and not meeting.notes_requested
    finally:
        await rig.registry.stop()


async def test_no_notice_recording_refuses_notes_on(tmp_path, caplog):
    rig = NotesRig(tmp_path, record_notice=False)
    try:
        meeting = await rig.open()
        assert await rig.notes_on() == "unavailable"  # no key at all
        rig.backend.config["meeting_notice_key"] = "ab" * 32  # a key whose recording isn't there yet
        assert await rig.notes_on() == "unavailable"
        assert rig.rooms.keeva_added == [] and not meeting.notes_requested
        assert [r for r in caplog.records if r.levelno == logging.ERROR and "notice" in r.getMessage()]
    finally:
        await rig.registry.stop()


async def test_the_live_card_says_whether_keeva_is_taking_notes(rig):
    meeting = await rig.open()
    assert meeting.live()["notes"] is False
    meeting.notes_requested = True  # asked for, not taking them yet
    assert meeting.live()["notes"] is False
    meeting.notes_session = object()
    assert meeting.live()["notes"] is True


async def test_notes_on_twice_is_already(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    assert await rig.registry.notes_on(UUID, by="Sam Lee") == "already"
    assert len(rig.rooms.keeva_added) == 1


async def test_notes_off_stops_her(rig):
    meeting, session, bridge, writer, task = await started(rig)
    assert await rig.registry.notes_off(UUID, by="Sam Lee", reason="asked") == "stopped"
    assert task.done() and meeting.notes_ended_reason == "asked"
    assert await rig.registry.notes_off(UUID, by="Sam Lee", reason="asked") == "not_found"


async def test_her_leg_never_keeps_the_meeting_open_and_the_transcript_reaches_the_record(rig):
    meeting, session, bridge, writer, task = await started(rig)
    rig.registry.call_finished(UUID, call_payload())  # the call's own record, which the meeting's waits for
    bridge.room_says("The invoice is due on Friday.")
    bridge.transcripts.append({"speaker": "ai", "text": "a reply nobody heard", "timestamp_ms": 0})
    rig.rooms.leave(meeting.room, rig.rooms.rung[0]["channel_id"])  # Sam hangs up: only the caller and Keeva left
    await asyncio.wait_for(task, 3)
    assert meeting.ended_at is not None and meeting.notes_ended_reason == "meeting_ended"
    assert ("Room", "The invoice is due on Friday.") in meeting.notes_transcript
    assert all(speaker == "Room" for speaker, _ in meeting.notes_transcript)
    assert "a reply nobody heard" not in str(meeting.notes_transcript)
    await until(lambda: rig.backend.ingested)
    record = rig.backend.ingested[0][1]
    assert_valid_ingest(record)
    assert record["meeting"]["notes"] is True and record["meeting"]["notes_ended_reason"] == "meeting_ended"
    assert record["meeting"]["notes_started_at"]
    assert [p for p in record["meeting"]["people"] if p["kind"] == "keeva"]


async def test_dropping_keeva_from_the_dashboard_stops_her_notes(rig):
    meeting, session, bridge, writer, task = await started(rig)
    keeva = rig.keeva(meeting)
    assert await rig.registry.drop(UUID, keeva.id, by="Sam Lee", user_id=99) == "dropped"
    assert task.done() and meeting.notes_ended_reason == "asked" and keeva.dropped_by == "Sam Lee"


# ------------------------------------------------------------------ her instructions and tools


def test_the_meeting_tools_are_the_three_she_may_use():
    declared = build_meeting_tools()[0]["function_declarations"]
    assert [d["name"] for d in declared] == ["add_person", "who_is_here", "stop_notes"]


def test_the_meeting_instruction_keeps_her_silent_unless_named():
    text = build_system_instruction("Be cheerful and sell things.", "Acme", {"customer_service": "2000"},
                                    receptionist_name="Keeva", staff=STAFF, meeting=True)
    assert "I can only add people or take notes in a meeting." in text
    assert "Outside numbers can only be added from the dashboard." in text
    assert "Ahmed Saleh" in text and "customer service" in text and "Keeva" in text
    assert "sell things" not in text and "1002" not in text  # no persona, never an extension


def test_the_meeting_instruction_lets_her_introduce_herself_when_asked():
    text = build_system_instruction("Be cheerful.", "Acme", {"customer_service": "2000"},
                                    receptionist_name="Keeva", staff=STAFF, meeting=True)
    assert "introduce yourself" in text and "the AI receptionist for Acme" in text
    assert "Speak only when someone says your name, Keeva" in text  # still silent unless named


def test_the_service_builds_her_bridge_with_the_meeting_instruction():
    from telephony.server import build_service

    bridge = build_service().meetings.notes_bridge({**CONFIG, "gemini_api_key": "k", "ai_persona_prompt": "x"})
    assert "I can only add people or take notes in a meeting." in bridge.system_instruction
    assert [d["name"] for d in bridge.tools[0]["function_declarations"]] == ["add_person", "who_is_here",
                                                                            "stop_notes"]
    assert bridge.max_resumes >= 12  # an hour of notes outlives six ten-minute connections


# ------------------------------------------------------------------ final review (S2-S5, S7)


async def test_notes_that_end_while_her_leg_is_being_added_hang_that_leg_up(rig):
    meeting = await rig.open()
    real = rig.rooms.add_keeva

    async def add_keeva(room, notes_uuid):
        channel = await real(room, notes_uuid)
        await rig.registry.notes_off(UUID, by="Sam Lee")  # switched off while Asterisk was adding her leg
        return channel

    rig.rooms.add_keeva = add_keeva
    assert await rig.registry.notes_on(UUID, by="Sam Lee") == "unavailable"
    keeva = rig.keeva(meeting)
    assert keeva.channel and keeva.channel in rig.rooms.hung_up
    assert all(m.channel != keeva.channel for m in rig.rooms.members_by_room[meeting.room])
    assert not meeting.notes_requested and meeting.notes_session is None


async def test_the_poll_never_marks_a_running_keeva_as_left(rig):
    meeting, session, bridge, writer, task = await started(rig)
    keeva = rig.keeva(meeting)
    rig.rooms.leave(meeting.room, keeva.channel)  # the room's list doesn't show her Local leg for a moment
    reads = rig.rooms.member_reads
    await until(lambda: rig.rooms.member_reads >= reads + 3)
    assert keeva.state == "in" and meeting.notes_session is session and not task.done()


async def test_a_notes_session_that_never_stops_does_not_hold_up_the_record(rig, monkeypatch):
    monkeypatch.setattr(meetings_module, "NOTES_STOP_SECONDS", 0.2)
    meeting, session, bridge, writer, task = await started(rig)
    keeva = rig.keeva(meeting)

    async def stuck(reason):
        await asyncio.Event().wait()

    monkeypatch.setattr(session, "stop", stuck)
    rig.registry.call_finished(UUID, call_payload())
    bridge.room_says("The invoice is due on Friday.")
    assert await asyncio.wait_for(rig.registry.notes_off(UUID, by="Sam Lee"), 3) == "stopped"
    assert await asyncio.wait_for(rig.registry.end(UUID, by="Sam Lee"), 3) == "ended"
    await until(lambda: rig.backend.ingested, timeout=3)
    record = rig.backend.ingested[0][1]
    assert_valid_ingest(record)
    assert record["meeting"]["notes_ended_reason"] in ("asked", "meeting_ended")
    assert "The invoice is due on Friday." in str(record["transcripts"])
    assert keeva.channel in rig.rooms.hung_up


async def test_a_number_spelled_out_is_never_read_back(rig):
    meeting, session, bridge, writer, _ = await started(rig)
    bridge.room_says("Keeva, add oh five oh one two three.")
    bridge.tool("add_person", name="oh five oh one two three")
    await until(lambda: bridge.tool_results)
    result = bridge.tool_results[0][1]
    assert result["ok"] is False and result["say"] == "I can't find that person."
