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
    REPLY_DONE,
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
# After her reply ends, the room's transcription can still be arriving: words before the room has been quiet for
# TRAIL_QUIET_SECONDS (TRAIL_MAX_SECONDS at most) belong to the turn that is over (NotesSession._follow_room).
TRAIL_QUIET_SECONDS, TRAIL_MAX_SECONDS = 0.4, 3.0
TOOL_GRACE_SECONDS = 1.0  # after an empty turn, a tool call from that turn may still arrive (separate queues)
NAMED_SECONDS = 15.0  # a turn naming her that got no reply or tool call by then is over (a long request fits)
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
    - the room's current turn names her: the room's words transcribed since her last reply ended (or since a pause of
      TURN_PAUSE_SECONDS) contain her name, case-insensitive, as a whole word ("Keevah" or "Keevas" don't, nor does
      part of her name; an empty transcript never does). A turn ends at once when the room speaks over her
      (INTERRUPTED: what follows is the new turn, so a barge-in is answered); when a reply ends, words still arriving
      before the room has been quiet for TRAIL_QUIET_SECONDS (transcription trails) belong to the turn that ended, and
      the gate stays shut meanwhile (3 s at most); a turn that named her but that Gemini answered with an empty turn
      (no audio, no tool call) only mentioned her, and is over; a turn that named her but got no reply or tool call
      within NAMED_SECONDS is over. The rules and their bounds are in _follow_room, or
    - she is giving a reply the session asked for: her opening line, the answer to a tool call someone asked for by
      name, or her goodbye at the time limit (until that reply is complete, ASKED_REPLY_SECONDS at most). For her
      opening line and goodbye, a reply already under way when they're asked for is not it (_ask_reply).
    Anything else Gemini says is dropped, not queued: nothing held back is ever played later. A name said in an earlier
    turn doesn't open a later one. Tools run only for a turn that names her; otherwise the model is told to say nothing.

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
        self._turn_start = 0  # where the room's current turn begins, in _room_text()
        self._room_seen = 0  # how much room text there was when last looked at, and when it last grew
        self._room_grew_at = time.monotonic()
        self._tools_running = 0
        self._asked_until = 0.0  # a reply the session asked for is let out until then (0: none)
        self._asked_spoke = False
        self._asked_armed = False  # the reply that was under way when it was asked for has ended
        self._asked_done = asyncio.Event()
        self._in_reply = False  # Gemini's audio has started and its REPLY_DONE (or INTERRUPTED) hasn't come yet
        self._closing_at: float | None = None  # her reply ended then; the room's words since still belong to its turn
        self._named_at: float | None = None  # when the current turn was first seen to name her
        self._ending_at: float | None = None  # a turn that only mentioned her ends then, at _ending_mark (_empty_turn)
        self._ending_mark = 0
        self._last_done_audio = False  # the last REPLY_DONE ended a reply with audio: its turn_complete may follow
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
        """The room's current turn says her name, for her audio. Shut while a turn is closing (the room's words still
        arriving then belong to the turn just over) or ending after an empty turn (see _follow_room)."""
        return self._ending_at is None and self._named_for_tool()

    def _named_for_tool(self) -> bool:
        """The room's current turn says her name, for a tool call: a turn ending after an empty turn still counts, as
        the tool call Gemini answered it with may reach the session after that turn's REPLY_DONE."""
        text = self._follow_room()
        return self._closing_at is None and self._name.search(text, self._turn_start) is not None

    def _follow_room(self) -> str:
        """The room's text, and where its current turn begins (_turn_start). How a turn ends:
        - INTERRUPTED (the room spoke over her reply): at once. Gemini says so because new speech has started, so every
          word transcribed after it is the new turn's: a barge-in ("Keeva, add Ahmed") is answered.
        - REPLY_DONE after a reply with audio (_close_turn): the room's transcription can trail the reply, so the turn
          is closing until the room has been quiet for TRAIL_QUIET_SECONDS. Words arriving before that quiet still
          belong to the turn that ended (a name among them opens nothing), and the gate stays shut meanwhile; the first
          words after it start the new turn, so a request after the natural pause is heard whole. Room talk that
          never pauses ends the closing after TRAIL_MAX_SECONDS with all of it in the old turn (fails closed: a
          request run straight on from the room's last words, with no interruption and no pause, is missed).
        - A REPLY_DONE with no audio since the last one, straight after a reply's own REPLY_DONE, is that reply's
          turn_complete (after its generation_complete): it changes nothing. Any other audio-less REPLY_DONE is an
          empty turn: Gemini heard the room and kept quiet (_empty_turn). A turn that says her name and got that is
          over, as she was only mentioned ("Keeva's got that"): her audio is shut at once, and the turn ends
          TOOL_GRACE_SECONDS later, at the words heard by that REPLY_DONE. Meanwhile a tool call still counts as that
          turn's (Gemini can answer "Keeva, add Ahmed" with a tool call alone, and the session may see it after the
          REPLY_DONE: they come on separate queues), and it keeps the turn. A turn without her name is left alone.
          Fails closed: a request answered by speech after an empty REPLY_DONE is not heard. (Not covered: a reply
          with a single REPLY_DONE followed by an empty turn with a single one. That one is taken as the reply's second,
          and the mention stays open until one of the other ends below, NAMED_SECONDS at most.)
        - A turn that named her but got neither a reply nor a tool call within NAMED_SECONDS is over, so chatter that
          never pauses can't keep it open (meanwhile Gemini's reply to such chatter would pass: the gate is a name,
          and a name said about her, not to her, opens it for that long).
        - Words after TURN_PAUSE_SECONDS of quiet start a new turn (Gemini may not reply to every turn).
        Growth is seen when this runs: on every chunk of her audio, every tool call and every TURN_POLL_SECONDS."""
        text = self._room_text()
        now = time.monotonic()
        busy = self._tools_running or self._asked_until or self._in_reply
        grew = len(text) != self._room_seen
        if self._closing_at is not None:
            quiet_for = now - max(self._closing_at, self._room_grew_at)
            if quiet_for >= TRAIL_QUIET_SECONDS:  # quiet since the reply: what came before is the old turn's
                self._turn_start = self._room_seen if grew else len(text)
                self._closing_at = self._named_at = None
            elif now - self._closing_at >= TRAIL_MAX_SECONDS:
                self._turn_start, self._closing_at, self._named_at = len(text), None, None
        elif grew and not busy and now - self._room_grew_at >= TURN_PAUSE_SECONDS:
            self._turn_start, self._named_at = self._room_seen, None
        if self._ending_at is not None and not self._tools_running and now >= self._ending_at:
            self._turn_start = max(self._turn_start, self._ending_mark)
            self._ending_at = self._named_at = None
        if grew:
            self._room_seen, self._room_grew_at = len(text), now
        if self._closing_at is None and not busy and self._name.search(text, self._turn_start) is not None:
            self._named_at = self._named_at or now
            if now - self._named_at >= NAMED_SECONDS:
                self._turn_start, self._named_at = len(text), None
        return text

    def _close_turn(self) -> None:
        """Her reply is over: the turn closes once the room's late words are in (see _follow_room)."""
        self._follow_room()  # words already in before the reply ended are measured from their own time
        self._closing_at = time.monotonic()

    def _new_turn(self) -> None:
        """The room spoke over her: the turn ends now, and what is transcribed next is the new one's."""
        self._turn_start, self._closing_at, self._named_at = len(self._follow_room()), None, None
        self._ending_at = None

    def _empty_turn(self) -> None:
        """Gemini kept quiet: a turn that only mentioned her ends (see _follow_room)."""
        if self._tools_running or self._asked_until or self._closing_at is not None or self._ending_at is not None:
            return
        text = self._follow_room()
        if self._name.search(text, self._turn_start) is not None:
            self._ending_at, self._ending_mark = time.monotonic() + TOOL_GRACE_SECONDS, len(text)

    def _ask_reply(self, *, after_current: bool = False) -> None:
        """Her next reply is one the session asked for: it goes out (see the gate). after_current, for what the session
        asks of her by itself (her opening line, the goodbye): a reply already under way (Gemini answering chatter)
        isn't it, so the window counts only from that reply's end (REPLY_DONE or INTERRUPTED). A tool's answer needs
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
        self._close_turn()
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
            if item is INTERRUPTED or item is REPLY_DONE:
                had_audio, self._in_reply = self._in_reply, False
                after_reply, self._last_done_audio = self._last_done_audio, item is REPLY_DONE and had_audio
                if item is REPLY_DONE and not had_audio:
                    if not after_reply:  # not a reply's own turn_complete: Gemini kept quiet
                        self._empty_turn()
                    continue
                if item is INTERRUPTED:  # the room talked over her: she stops
                    self._outbuf.clear()
                if self._asked_open():
                    if not self._asked_armed:
                        self._arm_asked()  # the reply under way when it was asked for is over; the asked one is next
                    elif item is REPLY_DONE and self._asked_spoke:  # before any of it: the reply before a tool's answer
                        self._end_asked()
                elif self._tools_running:
                    pass  # the turn that asked for the tool goes on until her answer to it
                elif item is INTERRUPTED:
                    self._new_turn()  # new speech has started: what's transcribed next is the new turn
                else:
                    self._close_turn()  # the turn that named her (if one did) is over, once its late words are in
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
            if not await self._addressed_soon():
                log.info("Call %s: Keeva's %s wasn't asked for by name; ignored", self.meeting.call_uuid, call.name)
                await self.bridge.send_tool_result(call, {"ok": False, "next_step": NOT_ASKED})
                continue
            self._tools_running += 1
            self._ending_at = None  # a tool call keeps the turn it answers, even after an empty REPLY_DONE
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

    async def _addressed_soon(self) -> bool:
        deadline = time.monotonic() + NAME_WAIT_SECONDS
        while not self._named_for_tool():
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(0.05)
        return True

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
