"""Meetings (#57): Keeva in the room as the silent note-taker.

MeetingRegistry.notes_on puts her leg in a meeting's ConfBridge room (rooms.add_keeva: a Local channel whose other half
runs AudioSocket back to the service), and the service hands that connection to her NotesSession. The session sends the
room's mix to a Gemini Live session (the meeting instruction and three tools, telephony/gemini_audio_bridge.py) and
keeps what the room said as the meeting's transcript: one mixed stream, so every line is ("Room", text).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from contextlib import suppress
from typing import TYPE_CHECKING

from telephony.audio import ASTERISK_RATE, FRAME_BYTES, GEMINI_INPUT_RATE, GEMINI_OUTPUT_RATE, Resampler
from telephony.audiosocket import KIND_AUDIO, KIND_ERROR, KIND_HANGUP, encode_frame, read_frame
from telephony.gemini_audio_bridge import (
    INTERRUPTED,
    MEETING_NO_OUTSIDE,
    TURN_DONE,
    ToolCall,
    _plain_name,
    is_transient_error,
)
from telephony.meetings import Target
from telephony.noise import NoiseSuppressor

if TYPE_CHECKING:
    from telephony.meetings import Meeting, MeetingRegistry, Person

log = logging.getLogger(__name__)

ROOM = "Room"  # the speaker of every transcript line: Keeva can't tell people apart in the room's mix
ADDED_BY = "keeva (asked in the room)"
CONNECT_TRIES = 2  # a busy Gemini gets one more try
ASKED_REPLY_SECONDS = 10.0  # the longest a reply the session asked for (her line, a tool's answer, goodbye) is let out
NAME_WAIT_SECONDS = 1.0  # a tool call waits this long for her name to show in the room's transcription, which can lag
TURN_PAUSE_SECONDS = 4.0  # words after this long without any start a new turn, even if Gemini never replied
# After Gemini's turn ends, the room's transcription can still be arriving: words before the room has been quiet for
# TRAIL_QUIET_SECONDS (TRAIL_MAX_SECONDS at most) belong to the turn that is over (NotesSession._follow_room).
TRAIL_QUIET_SECONDS, TRAIL_MAX_SECONDS = 0.4, 3.0
TURN_POLL_SECONDS = 0.05  # how often the room's words are looked at between her audio and tool calls
DRAIN_SECONDS = 5.0  # her last words go out before her leg hangs up
NOTICE_REPLAY_DELAY = 1.0  # a joiner who missed the notice is in the room by then
_DIGITS = re.compile(r"\d")

OPENING = ('[System notice: you have just joined the meeting to take notes. Say exactly "{name} here, taking notes." '
           "and nothing else. Don't call any tools.]")
GOODBYE = ("[System notice: your time for taking notes in this meeting is up. Say exactly \"My time for taking notes "
           "is up, so I'm leaving now. Goodbye.\" and nothing else. Don't call any tools.]")
LEAVING = ('Say a short goodbye in one sentence, for example "I\'ll stop taking notes now. Goodbye." Don\'t call any '
           "tools.")
NOT_ASKED = "Nobody said your name, so nobody asked you. Say nothing, and don't call tools."
_ADDED = {
    "added": "{label} has joined.",
    "no_answer": "{label} didn't answer.",
    "declined": "{label} can't join right now.",
    "full": "This meeting is full, so I can't add anyone else.",
    "ended": "The meeting has ended.",
}


def _spoken(value: str) -> str:
    """A directory name as people say it: case, spaces and underscores don't matter."""
    return " ".join(value.replace("_", " ").split()).casefold()


class NotesSession:
    """Keeva's leg in a meeting's room: the room's mix to Gemini, and her voice to the room only through the gate.

    **The gate** (speaks_now): her audio reaches the room only while
    - the notice recording is playing (played by the session itself, never by Gemini), or
    - the room's current turn names her: the room's words transcribed since Gemini's last turn ended (or since a pause
      of TURN_PAUSE_SECONDS) contain her name, case-insensitive, as a whole word ("Keevah" or "Keevas" don't, nor does
      part of her name; an empty transcript never does). The room's turns end with Gemini's: at INTERRUPTED (what
      follows is the new turn, so a barge-in is answered) or at TURN_DONE (turn_complete, also of a turn she kept
      quiet in, so a turn that only mentioned her is over there); after TURN_DONE, words still arriving before the
      room has been quiet for TRAIL_QUIET_SECONDS (transcription trails) belong to the turn that ended, and the gate
      stays shut meanwhile (3 s at most). The rules and their bounds are in _follow_room, or
    - she is giving a reply the session asked for: her opening line, the answer to a tool call someone asked for by
      name, or her goodbye at the time limit (until that reply is complete, ASKED_REPLY_SECONDS at most). For her
      opening line and goodbye, a reply already under way when they're asked for is not it (_ask_reply).
    Anything else Gemini says is dropped, not queued: nothing held back is ever played later. A name said in an earlier
    turn doesn't open a later one. Tools run only when the turn the call came in names her (_asked_by_name); otherwise
    the model is told to say nothing.

    **The notice when she joins.** notice_played: every human in the room heard the notice as they joined (notes were
    asked for before anyone entered, this is the first start, and nobody's notice failed): she says only "<name> here,
    taking notes." Otherwise (notes switched on mid-meeting, switched on again, or someone joined without hearing it)
    the recording is played to the room first. While she is in, a joiner the dialplan couldn't play it to
    (Meeting.notice_missed, set by the service) hears it from her too. When in doubt the line is played: an extra notice
    is harmless, a missed one is not.

    **Ending** (reason, as MeetingRecord.notes_ended_reason): "asked" (stop_notes, the dashboard's notes off or Drop),
    "limit" (limit_seconds after her session came up she says goodbye and leaves), "meeting_ended", "failed" (her leg
    or her Live session never came up, or dropped). Her leg hangs up; the meeting carries on."""

    def __init__(self, meeting: Meeting, bridge, registry: MeetingRegistry, *, limit_seconds: float,
                 receptionist_name: str, notice: bytes | None = None, notice_played: bool = False,
                 config: dict | None = None) -> None:
        """notice: the meeting notice recording at 8 kHz (MeetingRegistry checked it is there). config: the
        organisation's settings: its staff directory and departments (the dashboard's directory) for add_person."""
        self.meeting = meeting
        self.bridge = bridge
        self.registry = registry
        self.timing = registry.timing
        self.limit_seconds = limit_seconds
        self.name = _plain_name(receptionist_name) or "Keeva"
        self.config = config or {}
        self._recording = bytes(notice or b"")
        self._notice = bytearray() if notice_played else bytearray(self._recording)  # played before anything else
        self.person: Person | None = None  # set by the registry
        self.notes_uuid = ""
        self.reason: str | None = None
        self.connected = asyncio.Event()  # her leg's audio is here and her Live session is up
        self._stopping = asyncio.Event()
        self._done = asyncio.Event()
        self._ran = False
        self._ended = False
        self._outbuf = bytearray()
        self._name = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, self.name.split())) + r"(?!\w)",
                                re.IGNORECASE)
        # Where each of the room's turns begins in _room_text(), one per turn Gemini has ended (INTERRUPTED or
        # TURN_DONE): turn n is the one a ToolCall with turn=n belongs to. None: the turn hasn't begun, as the words
        # of the one before may still be arriving (_trail_from).
        self._starts: list[int | None] = [0]
        self._trail_from: float | None = None  # the last turn ended then (TURN_DONE); its late words are still its own
        self._room_seen = 0  # how much room text there was when last looked at, and when it last grew
        self._room_grew_at = time.monotonic()
        self._tools_running = 0
        self._asked_until = 0.0  # a reply the session asked for is let out until then (0: none)
        self._asked_spoke = False
        self._asked_armed = False  # the reply that was under way when it was asked for has ended
        self._asked_done = asyncio.Event()
        self._in_reply = False  # Gemini's audio has started in this turn (cleared when the turn ends)
        self._missed_since: float | None = None
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ the transcript and the gate

    @property
    def transcript(self) -> list[tuple[str, str]]:
        """What the room said, ("Room", text) per turn. Never Keeva's own words: most of them nobody heard."""
        return [(ROOM, t["text"]) for t in self.bridge.transcripts if t.get("speaker") == "caller" and t.get("text")]

    def _room_text(self) -> str:
        return "\n".join(text for _, text in self.transcript)

    def speaks_now(self) -> bool:
        """Whether her audio reaches the room right now (see the class docstring)."""
        return bool(self._notice) or self._gemini_may_speak()

    def _gemini_may_speak(self) -> bool:
        return (self._asked_open() and self._asked_armed) or self._addressed()

    def _addressed(self) -> bool:
        """The room's current turn says her name (see _follow_room). Shut while it hasn't begun: the words still
        arriving then belong to the turn just over."""
        return self._named_in(len(self._starts) - 1, self._follow_room())

    def _named_in(self, turn: int, text: str) -> bool:
        """Turn `turn`'s words say her name: from its start to the next turn's (or the end, while it has none)."""
        start = self._starts[turn]
        if start is None:
            return False
        end = self._starts[turn + 1] if turn + 1 < len(self._starts) else None
        return self._name.search(text, start, len(text) if end is None else end) is not None

    def _follow_room(self) -> str:
        """The room's text, and where its turns begin (_starts). The room's turns are Gemini's: one ends exactly when
        Gemini's turn does, and nothing else ends one but the pause below. No timer keeps a turn open.
        - INTERRUPTED (the room spoke over her): at once. Gemini says so because new speech has started, so every word
          transcribed after it is the new turn's: a barge-in ("Keeva, add Ahmed") is answered. The interrupted turn's
          own turn_complete, which Gemini sends after it, the bridge doesn't pass on (mark_turns), so it can't end
          the barge-in's turn.
        - TURN_DONE (turn_complete; with or without a reply, so a turn that only mentioned her, "Keeva's notes are on",
          ends at it too): the room's transcription can trail it, so the next turn hasn't begun until the room has
          been quiet for TRAIL_QUIET_SECONDS. Words arriving before that quiet still belong to the turn that ended (a
          name among them opens nothing), and the gate stays shut meanwhile; the first words after it begin the next
          turn, so a request after the natural pause is heard whole. Room talk that never pauses begins it after
          TRAIL_MAX_SECONDS with all of that talk in the old turn (fails closed: a request run straight on from the
          room's last words, with no interruption and no pause, is missed).
        - Words after TURN_PAUSE_SECONDS of quiet begin a new turn, in case Gemini doesn't take a turn for every one
          (only while she isn't speaking, running a tool or giving an asked-for reply).
        Growth is seen when this runs: on every chunk of her audio, every tool call and every TURN_POLL_SECONDS."""
        text = self._room_text()
        now = time.monotonic()
        grew = len(text) != self._room_seen
        if self._starts[-1] is None:
            quiet_for = now - max(self._trail_from, self._room_grew_at)
            if quiet_for >= TRAIL_QUIET_SECONDS:  # quiet since the turn ended: what came before is the old turn's
                self._starts[-1], self._trail_from = (self._room_seen if grew else len(text)), None
            elif now - self._trail_from >= TRAIL_MAX_SECONDS:
                self._starts[-1], self._trail_from = len(text), None
        elif (grew and not (self._tools_running or self._asked_until or self._in_reply)
              and now - self._room_grew_at >= TURN_PAUSE_SECONDS):
            self._starts[-1] = self._room_seen
        if grew:
            self._room_seen, self._room_grew_at = len(text), now
        return text

    def _end_turn(self, *, trails: bool) -> None:
        """Gemini's turn is over: so is the room's, where the bridge placed its end (bridge.turn_ends: words
        transcribed after Gemini's event but before it got here are the next turn's). trails (TURN_DONE): the next one
        begins once the late words are in (see _follow_room); otherwise (INTERRUPTED) it begins there."""
        text = self._follow_room()  # words already in before the turn ended are measured from their own time
        ends, n = self.bridge.turn_ends, len(self._starts) - 1
        at = min(ends[n], len(text)) if n < len(ends) else len(text)
        if self._starts[-1] is None:
            self._starts[-1] = at  # a turn that never began: the one before ends here
        at = max(at, self._starts[-1])
        self._starts.append(None if trails else at)
        self._trail_from = time.monotonic() if trails else None

    def _ask_reply(self, *, after_current: bool = False) -> None:
        """Her next reply is one the session asked for: it goes out (see the gate). after_current, for what the session
        asks of her by itself (her opening line, the goodbye): a reply already under way (Gemini answering chatter)
        isn't it, so the window counts only from that reply's end (TURN_DONE or INTERRUPTED). A tool's answer needs
        no wait: the reply under way then is the one to the turn that asked for the tool, by name."""
        self._asked_until = time.monotonic() + ASKED_REPLY_SECONDS
        self._asked_armed = not (after_current and self._in_reply)
        self._asked_spoke = False
        self._asked_done.clear()

    def _arm_asked(self) -> None:
        self._asked_armed = True
        self._asked_until = time.monotonic() + ASKED_REPLY_SECONDS

    def _asked_open(self) -> bool:
        if self._asked_until and time.monotonic() >= self._asked_until:
            self._end_asked()
        return bool(self._asked_until)

    def _end_asked(self) -> None:
        self._asked_until = 0.0
        self._asked_done.set()

    # ------------------------------------------------------------------ lifecycle

    async def run(self, reader: asyncio.StreamReader, writer) -> None:
        """Her leg's AudioSocket connection, from the service: until she leaves, the meeting ends or her leg drops."""
        if self._stopping.is_set():  # stopped before her audio arrived (it came too late)
            writer.close()
            return
        self._ran = True
        try:
            self._spawn(self._pace_outbound(writer))  # first: AudioSocket ends a leg that hears nothing for 2 s
            try:
                await self._connect()
            except Exception as exc:  # noqa: BLE001 - however it failed, notes didn't start
                log.error("Call %s: Keeva's Live session for notes couldn't start (%s)", self.meeting.call_uuid,
                          type(exc).__name__)
                self._end("failed")
                return
            self.connected.set()
            if not self._notice:
                self._ask_reply(after_current=True)
                await self._tell(OPENING.format(name=self.name))
            waited = {self._spawn(self._pump_inbound(reader)), self._spawn(self._receive_model_audio()),
                      self._spawn(self._handle_tools()), self._spawn(self._stopping.wait())}
            self._spawn(self._watch())
            self._spawn(self._limit())
            await asyncio.wait(waited, return_when=asyncio.FIRST_COMPLETED)
            self._end("failed")  # her leg or her Live session went away without anyone asking
        finally:
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            with suppress(Exception):
                await self.bridge.close()
            writer.close()
            with suppress(Exception):
                await writer.wait_closed()
            self._end("failed")
            await self._finish()

    async def stop(self, reason: str) -> None:
        """End her notes (the first reason stands) and wait until she's gone: her leg hung up, the transcript kept."""
        self._end(reason)
        if self._ran:
            await self._done.wait()
        else:
            await self._finish()

    def _end(self, reason: str) -> None:
        if self.reason is None:
            self.reason = reason
        self._stopping.set()

    async def _finish(self) -> None:
        if self._ended:
            await self._done.wait()
            return
        self._ended = True
        try:
            await self.registry._notes_ended(self)
        finally:
            self._done.set()

    async def _connect(self) -> None:
        """Her Live session; she speaks only when asked (no greeting). Within connect_timeout."""
        deadline = time.monotonic() + self.timing.connect_timeout
        for attempt in range(1, CONNECT_TRIES + 1):
            try:
                await asyncio.wait_for(self.bridge.connect(greet=False),
                                       max(0.0, min(self.timing.connect_attempt_timeout, deadline - time.monotonic())))
                return
            except Exception as exc:
                pause = self.timing.connect_backoff
                if attempt == CONNECT_TRIES or not is_transient_error(exc) or time.monotonic() + pause >= deadline:
                    raise
                await asyncio.sleep(pause)

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        return task

    async def _tell(self, text: str) -> None:
        try:
            await self.bridge.notify(text)
        except Exception:
            log.warning("Call %s: couldn't send a notice to Keeva's Live session", self.meeting.call_uuid,
                        exc_info=True)

    async def _watch(self) -> None:
        """Turns that end in a pause, replies asked for that never came, and joiners who missed the notice."""
        while True:
            await asyncio.sleep(TURN_POLL_SECONDS)
            self._asked_open()
            self._follow_room()
            if self.meeting.notice_missed:
                now = time.monotonic()
                self._missed_since = self._missed_since or now
                if now - self._missed_since >= NOTICE_REPLAY_DELAY:
                    log.info("Call %s: someone joined without hearing the notice; Keeva plays it",
                             self.meeting.call_uuid)
                    self.meeting.notice_missed, self._missed_since = False, None
                    self._notice.extend(self._recording)

    async def _limit(self) -> None:
        await asyncio.sleep(self.limit_seconds)
        log.info("Call %s: Keeva's time for notes is up", self.meeting.call_uuid)
        self._ask_reply(after_current=True)
        await self._tell(GOODBYE)
        await self._leave("limit")

    async def _leave(self, reason: str) -> None:
        """Her last reply (asked for) said and played out, then she goes."""
        with suppress(TimeoutError):
            await asyncio.wait_for(self._asked_done.wait(), ASKED_REPLY_SECONDS)
        deadline = time.monotonic() + DRAIN_SECONDS
        while (self._outbuf or self._notice) and time.monotonic() < deadline:
            await asyncio.sleep(self.timing.frame_interval)
        self._end(reason)

    # ------------------------------------------------------------------ audio

    async def _pump_inbound(self, reader: asyncio.StreamReader) -> None:
        """The room's mix to Gemini. Returns when her leg hangs up (or goes dead)."""
        resampler = Resampler(ASTERISK_RATE, GEMINI_INPUT_RATE)
        denoiser = NoiseSuppressor() if self.config.get("noise_reduction", True) else None
        while True:
            try:
                frame = await asyncio.wait_for(read_frame(reader), self.timing.read_timeout)
            except TimeoutError:
                frame = None
            if frame is None or frame[0] in (KIND_HANGUP, KIND_ERROR):
                return
            kind, payload = frame
            if kind != KIND_AUDIO:
                continue  # keypad digits mean nothing here, and are never logged
            audio = denoiser.process(payload) if denoiser is not None else payload
            if audio:
                await self.bridge.send_audio(resampler.convert(audio))

    async def _receive_model_audio(self) -> None:
        resampler = Resampler(GEMINI_OUTPUT_RATE, ASTERISK_RATE)
        while True:
            item = await self.bridge.recv_audio()
            if item is None:
                return
            if item is INTERRUPTED or item is TURN_DONE:
                if item is INTERRUPTED:  # the room talked over her: she stops
                    self._outbuf.clear()
                self._end_turn(trails=item is TURN_DONE)
                self._in_reply = False
                if self._asked_open():
                    if not self._asked_armed:
                        self._arm_asked()  # the reply under way when it was asked for is over; the asked one is next
                    elif self._asked_spoke:  # before any of it: the turn before a tool's answer
                        self._end_asked()
                continue
            self._in_reply = True
            if self._gemini_may_speak():
                self._asked_spoke = self._asked_spoke or (self._asked_open() and self._asked_armed)
                self._outbuf.extend(resampler.convert(item))
            # else dropped: nobody asked her, and nothing held back is ever played later

    async def _pace_outbound(self, writer) -> None:
        """The notice, then her voice, paced to the AudioSocket cadence, and silence in between: AudioSocket ends a leg
        with nothing sent."""
        loop = asyncio.get_running_loop()
        next_tick = loop.time()
        while True:
            next_tick += self.timing.frame_interval
            delay = next_tick - loop.time()
            if delay < -0.1:
                next_tick, delay = loop.time(), 0.0
            await asyncio.sleep(max(0.0, delay))
            source = self._notice or self._outbuf
            frame = bytes(source[:FRAME_BYTES]).ljust(FRAME_BYTES, b"\x00")
            del source[:FRAME_BYTES]
            try:
                writer.write(encode_frame(KIND_AUDIO, frame))
                await writer.drain()
            except ConnectionError:
                return

    # ------------------------------------------------------------------ tools

    async def _handle_tools(self) -> None:
        handlers = {"add_person": self._add_person, "who_is_here": self._who_is_here, "stop_notes": self._stop_notes}
        while True:
            call = await self.bridge.get_tool_call()
            if call is None:
                return
            handler = handlers.get(call.name)
            if handler is None:
                await self.bridge.send_tool_result(call, {"error": f"Unknown tool {call.name}"})
                continue
            if not await self._asked_by_name(call):
                log.info("Call %s: Keeva's %s wasn't asked for by name; ignored", self.meeting.call_uuid, call.name)
                await self.bridge.send_tool_result(call, {"ok": False, "next_step": NOT_ASKED})
                continue
            self._tools_running += 1
            try:
                result = await handler(call)
            except Exception:
                log.exception("Call %s: Keeva's %s failed", self.meeting.call_uuid, call.name)
                result = {"ok": False, "say": "Sorry, that didn't work."}
            finally:
                self._tools_running -= 1
            self._ask_reply()  # her answer to it goes out
            await self.bridge.send_tool_result(call, result)
            if call.name == "stop_notes":
                self._spawn(self._leave("asked"))

    async def _asked_by_name(self, call: ToolCall) -> bool:
        """The turn the call came in (call.turn: the bridge counts the turns ended before it, so the queues' order
        doesn't matter) says her name. Its words may trail the call: while that turn can still grow (it's the current
        one, or its late words are still arriving), this waits NAME_WAIT_SECONDS at most for her name."""
        deadline = time.monotonic() + NAME_WAIT_SECONDS
        while True:
            text = self._follow_room()
            if call.turn < len(self._starts):  # the turns before it have all ended here too
                if self._named_in(call.turn, text):
                    return True
                if call.turn + 1 < len(self._starts) and self._starts[call.turn + 1] is not None:
                    return False  # its turn is over, every word of it in
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(TURN_POLL_SECONDS)

    async def _add_person(self, call: ToolCall) -> dict:
        """A colleague or a department, from the same directory the dashboard uses (its staff list and departments).
        Never a number: outside numbers are added only from the dashboard, and a number is never logged."""
        asked = " ".join(str(call.args.get("name") or "").split())[:80]
        if _DIGITS.search(asked):
            log.info("Call %s: a number was asked for in the room; refused (outside numbers only from the dashboard)",
                     self.meeting.call_uuid)
            return {"ok": False, "say": MEETING_NO_OUTSIDE}
        target = self._find(asked)
        if target is None:
            return {"ok": False, "say": f"I can't find {asked or 'them'} on the staff list or in the departments."}
        result = await self.registry.add(self.meeting.call_uuid, target, by=ADDED_BY, user_id=None)
        log.info("Call %s: Keeva was asked to add a %s: %s", self.meeting.call_uuid, target.kind, result)
        return {"ok": result == "added",
                "say": _ADDED.get(result, "I couldn't add {label}.").format(label=target.label)}

    def _find(self, asked: str) -> Target | None:
        """As the dashboard picks them (backend/routers/live_calls.py _target): the first staff member of that name with
        an extension, else the department of that name with one."""
        want = _spoken(asked)
        if not want:
            return None
        for person in self.config.get("staff_directory") or []:
            if (isinstance(person, dict) and isinstance(person.get("name"), str) and person.get("extension")
                    and _spoken(person["name"]) == want):
                return Target("staff", str(person["extension"]), person["name"][:80])
        for department, extension in (self.config.get("department_extensions") or {}).items():
            if extension and _spoken(department) == want:
                return Target("department", str(extension), department)
        return None

    async def _who_is_here(self, call: ToolCall) -> dict:
        """The people in the room now, by name; someone known only by a number is never read out."""
        names = []
        for person in self.meeting.people:
            if person.state != "in" or person.kind == "keeva":
                continue
            if person.kind == "outside":
                names.append("someone on an outside line")
            elif _DIGITS.search(person.label):
                names.append("the caller")
            else:
                names.append(person.label)
        if not names:
            return {"ok": True, "say": "Nobody else is on the call."}
        return {"ok": True, "say": f"On the call: {', '.join(names)}."}

    async def _stop_notes(self, call: ToolCall) -> dict:
        log.info("Call %s: Keeva was asked in the room to stop taking notes", self.meeting.call_uuid)
        return {"ok": True, "next_step": LEAVING}
