"""Meetings (#57): a call Keeva was handling becomes a ConfBridge room the caller and colleagues talk in.

Once the caller has left Keeva for the room, their CallSession is over and MeetingRegistry owns the call:
- ring(): rings someone into the room through the warm transfer's screening (a consult, telephony/consult.py), so they
  are told who is calling and asked first, and a voicemail, queue or menu is no answer. The presser's own phone is a
  direct consult: answering is the yes. Only a yes reaches [keevah-meeting]'s ConfBridge() (telephony/rooms.py).
- a poll of the room every poll_seconds: who is in, who has left, and the live card. An Asterisk that can't say is
  "unknown", never "empty". Once the caller is in, the meeting ends when at most one person is left and nobody is
  ringing; that person is hung up.
- the record: the call's own CallLog row (kind "meeting"), ingested once when the meeting ends, from the CallSession's
  finished payload (call_finished) and the meeting's people.
- a state file per meeting (<store_dir>/<call uuid>.meeting.enc, encrypted, owner-only), so a restart resumes it, or
  records it as lost if its room emptied meanwhile.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from backend.services.crypto import decrypt_value, encrypt_value
from telephony import notice
from telephony.consult import ACCEPTED, DECLINED, ConsultResult, await_outcome
from telephony.gemini_audio_bridge import _plain_name
from telephony.rooms import RoomMember, Rooms, room_name

if TYPE_CHECKING:
    from telephony.call_session import Backend, CallContext, Consults, Timing
    from telephony.meeting_notes import NotesSession

log = logging.getLogger(__name__)

STATE_SUFFIX = ".meeting.enc"
DEAD_LETTER_SUFFIX = ".json.enc"  # as CallSession's: scripts/replay_failed_ingest.py sends both again
DEFAULT_MAX_PEOPLE, MIN_PEOPLE, MAX_PEOPLE = 6, 3, 10  # in the room or ringing, the caller and the presser included
MAX_ATTEMPTS = 20  # everyone ever asked in, whatever came of it: the live card takes 20 people, the record 30
PAYLOAD_EXTRA_SECONDS = 15  # the call's own record comes after its summary (summary_timeout), and this much more
JOIN_CHECK_SECONDS = 0.25  # how often a yes (or the caller's move) is looked for in the room
_NUMBER = re.compile(r"[+0-9]{1,20}")  # what the record and the live card accept as a number
_SECRET_SETTINGS = ("gemini_api_key",)  # in memory for the legs' Gemini sessions; never in a state file
DEFAULT_NOTES_MINUTES, MIN_NOTES_MINUTES, MAX_NOTES_MINUTES = 60, 10, 60  # Keeva's notes, per session
UNTIL_THE_MEETING_ENDS_MINUTES = 240  # meetings_notes_minutes 0: no time limit but this safety one, so a stuck meeting can't run on
NOTES_ENDINGS = ("asked", "limit", "meeting_ended", "failed")  # MeetingRecord.notes_ended_reason
NOTES_STOP_SECONDS = 20.0  # the longest Keeva's notes are waited for to stop: a hang must never hold up the record

NotesOn = Literal["started", "already", "off", "unavailable"]
PersonState = Literal["ringing", "in", "left", "no_answer", "declined", "failed"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _short(value, limit: int = 80) -> str:
    return " ".join(str(value or "").split())[:limit]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _when(value) -> datetime | None:
    """A saved time back (naive UTC, as everything here is)."""
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed


@dataclass(frozen=True)
class Target:
    """Who to ring: a colleague from the staff directory, a department, an outside number (dial carries the outside
    line prefix, number the E.164) or the presser's own phone (the host)."""
    kind: Literal["staff", "department", "outside", "host"]
    dial: str
    label: str
    number: str | None = None


@dataclass
class Person:
    """Someone in the meeting or asked into it. channel: their Originate ChannelId (Asterisk's Uniqueid for the leg),
    or the caller's channel name. user_id: the dashboard user this person is (the presser), so Leave finds them."""
    id: str
    label: str
    kind: Literal["caller", "staff", "department", "outside", "keeva"]
    dial: str | None
    number: str | None  # the E.164 for an outside number, else the extension dialled; the caller's caller ID
    channel: str
    state: PersonState = "ringing"
    added_by: str | None = None
    user_id: int | None = None
    joined_at: datetime | None = None
    left_at: datetime | None = None
    dropped_by: str | None = None

    def number_shown(self) -> str | None:
        return self.number if self.number and _NUMBER.fullmatch(self.number) else None

    def record(self) -> dict:
        return {"label": self.label, "kind": self.kind, "number": self.number_shown(), "added_by": self.added_by,
                "outcome": {"in": "joined", "left": "joined", "ringing": "no_answer"}.get(self.state, self.state),
                "joined_at": _iso(self.joined_at), "left_at": _iso(self.left_at), "dropped_by": self.dropped_by}

    def to_dict(self) -> dict:
        return {**asdict(self), "joined_at": _iso(self.joined_at), "left_at": _iso(self.left_at)}

    @classmethod
    def from_dict(cls, data: dict) -> Person:
        return cls(**{**data, "joined_at": _when(data.get("joined_at")), "left_at": _when(data.get("left_at"))})


@dataclass(eq=False)
class Meeting:
    call_uuid: str
    tenant_id: int
    room: str
    trunk: str
    asked_by: str
    asked_by_user_id: int | None
    started_at: datetime
    max_people: int
    brief: dict  # who is calling and why, as the colleagues asked in are told (consult.build_consult_instruction)
    settings: dict = field(repr=False)  # the legs' settings: holds the Gemini key, so never saved or logged
    people: list[Person] = field(default_factory=list)
    opened: bool = False  # the caller is in the room: from now on the meeting owns the live card, and can end
    ended_at: datetime | None = None
    end_reason: Literal["last_left", "ended", "lost"] | None = None
    ended_by: str | None = None
    call_payload: dict | None = field(default=None, repr=False)
    ring_seconds: int | None = None  # the organisation's ring time (None, from an older state file: the service's)
    via: Literal["dashboard", "phone"] = "dashboard"
    asked_by_extension: str | None = None  # the staff extension that asked, for a phone request (never an email)
    notes_requested: bool = False  # notes were asked for (or Keeva is taking them): each joiner hears the notice
    # Keeva's notes (telephony/meeting_notes.py): asked for at least once; when her leg first came up; how they ended.
    notes: bool = False
    notes_started_at: datetime | None = None
    notes_ended_reason: Literal["asked", "limit", "meeting_ended", "failed"] | None = None
    # Someone joined with notes requested but the notice couldn't be played to them (no recording, or it failed to
    # load): Keeva plays it.
    notice_missed: bool = False
    # This process only:
    notes_session: NotesSession | None = field(init=False, repr=False, default=None)  # Keeva in the room now
    # What the room said while Keeva took notes, every session's: ("Room", text), never a person's name (one mixed
    # stream). For the meeting's summary and transcript; in the state file once a notes session has ended.
    notes_transcript: list[tuple[str, str]] = field(init=False, repr=False, default_factory=list)
    lock: asyncio.Lock = field(init=False, repr=False, default_factory=asyncio.Lock)  # the people limit
    # Person id -> the task ringing and asking them: Drop stops one, End and discard all of them.
    rings: dict[str, asyncio.Task] = field(init=False, repr=False, default_factory=dict)
    poll: asyncio.Task | None = field(init=False, repr=False, default=None)
    payload_ready: asyncio.Event = field(init=False, repr=False, default_factory=asyncio.Event)
    posted_at: float = field(init=False, repr=False, default=0.0)

    def count(self, *states: str) -> int:
        """People (Keeva isn't one) in any of `states`."""
        return sum(p.state in states and p.kind != "keeva" for p in self.people)

    def caller(self) -> Person:
        return next(p for p in self.people if p.kind == "caller")

    def live(self) -> dict:
        """The live card's meeting (backend LiveMeeting)."""
        return {"asked_by": self.asked_by, "started_at": _iso(self.started_at), "max_people": self.max_people,
                "notes": self.notes_session is not None,
                "people": [{"id": p.id, "label": p.label, "kind": p.kind, "state": p.state,
                            "joined_at": _iso(p.joined_at), "user_id": p.user_id} for p in self.people]}

    def record(self) -> dict:
        """The call log's meeting (backend MeetingRecord)."""
        return {"asked_by": self.asked_by, "asked_by_user_id": self.asked_by_user_id, "via": self.via,
                "asked_by_extension": self.asked_by_extension,
                "started_at": _iso(self.started_at), "ended_at": _iso(self.ended_at or _utcnow()),
                "end_reason": self.end_reason, "ended_by": self.ended_by, "notes": self.notes,
                "notes_started_at": _iso(self.notes_started_at), "notes_ended_reason": self.notes_ended_reason,
                "people": [p.record() for p in self.people]}

    def to_dict(self) -> dict:
        """What the state file holds: everything but this process's tasks, and the settings without their secrets."""
        return {"call_uuid": self.call_uuid, "tenant_id": self.tenant_id, "room": self.room, "trunk": self.trunk,
                "asked_by": self.asked_by, "asked_by_user_id": self.asked_by_user_id,
                "started_at": _iso(self.started_at), "max_people": self.max_people, "brief": self.brief,
                "settings": {k: v for k, v in self.settings.items() if k not in _SECRET_SETTINGS},
                "people": [p.to_dict() for p in self.people], "opened": self.opened,
                "ended_at": _iso(self.ended_at), "end_reason": self.end_reason, "ended_by": self.ended_by,
                "call_payload": self.call_payload, "ring_seconds": self.ring_seconds, "via": self.via,
                "asked_by_extension": self.asked_by_extension, "notes_requested": self.notes_requested,
                "notes": self.notes, "notes_started_at": _iso(self.notes_started_at),
                "notes_ended_reason": self.notes_ended_reason, "notice_missed": self.notice_missed,
                "notes_transcript": [list(line) for line in self.notes_transcript]}

    @classmethod
    def from_dict(cls, data: dict) -> Meeting:
        data = dict(data)
        transcript = data.pop("notes_transcript", None)  # not an init field; absent from an older state file
        meeting = cls(**{**data, "started_at": _when(data["started_at"]), "ended_at": _when(data.get("ended_at")),
                         "notes_started_at": _when(data.get("notes_started_at")),
                         "people": [Person.from_dict(p) for p in data["people"]]})
        meeting.notes_transcript = [(str(s), str(t)) for s, t in transcript or []]
        return meeting


def _seen(person: Person, members: list[RoomMember]) -> bool:
    return bool(person.channel) and any(person.channel in (m.uniqueid, m.channel) for m in members)


def _caller_label(ctx: CallContext, brief: dict) -> str:
    for value in (brief.get("caller_name"), brief.get("saved_name"), ctx.caller_name, ctx.caller_id):
        label = _short(value)
        if label and label.lower() != "unknown":
            return label
    return "Caller"


def _max_people(config: dict) -> int:
    value = config.get("meetings_max_people")
    return min(max(value, MIN_PEOPLE), MAX_PEOPLE) if isinstance(value, int) else DEFAULT_MAX_PEOPLE


def notes_seconds(config: dict) -> int:
    """How long Keeva may take notes: the organisation's meetings_notes_minutes, kept within 10 to 60 whatever the
    config says (60 when it says nothing usable). 0 means until the meeting ends, which is a four-hour safety limit."""
    value = config.get("meetings_notes_minutes")
    usable = isinstance(value, int) and not isinstance(value, bool)
    if usable and value == 0:
        return UNTIL_THE_MEETING_ENDS_MINUTES * 60
    minutes = min(max(value, MIN_NOTES_MINUTES), MAX_NOTES_MINUTES) if usable else DEFAULT_NOTES_MINUTES
    return minutes * 60


def _write_private(path: Path, text: str) -> None:
    """Owner-only, and whole or not at all: written beside it, then moved into place."""
    temp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        with suppress(OSError):
            temp.unlink()
        raise


class MeetingRegistry:
    def __init__(self, rooms: Rooms, consults: Consults, backend: Backend, *, timing: Timing,
                 store_dir: Path | None, poll_seconds: float = 2.0, heartbeat_seconds: float = 600,
                 dead_letter_dir: Path | None = None, notice_dir: Path | None = None,
                 notes_bridge: Callable[[dict], Any] | None = None,
                 meeting_summarizer: Callable[..., Awaitable[Any]] | None = None) -> None:
        """consults: the service's consult registry. store_dir: the state files (None: none, a restart loses the
        meetings). dead_letter_dir: where a record the backend didn't take is kept for replay (CallSession's).
        heartbeat_seconds: a quiet meeting is posted this often, so the dashboard (which drops a card it hasn't heard
        of in 2 hours) keeps it. notice_dir: the AI notice recordings, the meeting notice's among them.
        notes_bridge: Keeva's Live session for a meeting, from the organisation's settings (None: no notes).
        meeting_summarizer: (transcript, people, config) -> Notes, the summary and action items of a meeting with
        notes (None: the record has none)."""
        self.notice_dir = notice_dir
        self.meeting_summarizer = meeting_summarizer
        self.notes_bridge = notes_bridge
        self.rooms = rooms
        self.consults = consults
        self.backend = backend
        self.timing = timing
        self.store_dir = store_dir
        self.dead_letter_dir = dead_letter_dir
        self.poll_seconds = poll_seconds
        self.heartbeat_seconds = heartbeat_seconds
        self.meetings: dict[str, Meeting] = {}  # call_uuid -> its meeting, from create() until its record is sent
        # notes_uuid -> the session hearing the room through Keeva's leg, until her leg's AudioSocket reaches the
        # service, whose handler takes it from here (once) and hands it that connection.
        self.notes: dict[str, NotesSession] = {}
        self._tasks: set[asyncio.Task] = set()  # everything started here: stop() cancels it
        self._warned_no_meeting_context = False

    # ------------------------------------------------------------------ the call becoming a meeting

    def create(self, ctx: CallContext, *, asked_by: str, user_id: int | None, brief: dict, settings: dict,
               via: Literal["dashboard", "phone"] = "dashboard", asked_by_extension: str | None = None,
               notes_requested: bool = False) -> Meeting:
        """A call Keeva is handling is becoming a meeting: the caller is its first person, still with Keeva. via,
        asked_by_extension and notes_requested are in its first save."""
        caller = Person(id=secrets.token_hex(4), label=_caller_label(ctx, brief), kind="caller", dial=None,
                        number=(ctx.caller_id or "").strip() or None, channel=ctx.channel)
        meeting = Meeting(call_uuid=ctx.call_uuid, tenant_id=ctx.tenant_id, room=room_name(ctx.call_uuid),
                          trunk=ctx.trunk, asked_by=_short(asked_by), asked_by_user_id=user_id, started_at=_utcnow(),
                          max_people=_max_people(ctx.config), brief=dict(brief),
                          settings={**settings, **({"meeting_notice_key": key} if (key := ctx.config.get("meeting_notice_key")) else {})},
                          people=[caller], ring_seconds=self.timing.for_call(ctx.config).ring_timeout, via=via,
                          asked_by_extension=asked_by_extension, notes_requested=notes_requested)
        self.meetings[ctx.call_uuid] = meeting
        self._save(meeting)
        log.info("Call %s: becoming a meeting, asked for by %s", ctx.call_uuid, meeting.asked_by)
        return meeting

    async def admit_caller(self, meeting: Meeting, *, left_keeva: Callable[[], bool] = lambda: False) -> bool:
        """Move the caller from Keeva into the room, and open the meeting: from then on it owns the call. False only
        while the caller is certainly still with Keeva: the move failed and their audio to Keeva is still open
        (left_keeva() False), as it wouldn't be had Asterisk moved them with its answer lost. A caller who may be in
        the room but isn't seen there is the poll's to decide: an unknown read carries on, a read without them ends
        the meeting (and _close hangs their channel up)."""
        caller = meeting.caller()
        try:
            moved = await self.rooms.move_in(caller.channel, meeting.room)
        except Exception:
            log.exception("Call %s: moving the caller into the meeting failed", meeting.call_uuid)
            moved = False
        if not moved:
            await asyncio.sleep(JOIN_CHECK_SECONDS)  # a move that did happen has closed their audio to Keeva by now
            if not left_keeva():
                log.warning("Call %s: the caller couldn't be moved into the meeting's room", meeting.call_uuid)
                return False
            log.warning("Call %s: Asterisk didn't confirm the caller's move, but they've left Keeva; the meeting goes "
                        "on", meeting.call_uuid)
        if not await self._wait_in_room(meeting, caller):
            log.warning("Call %s: the caller isn't seen in the meeting's room; it ends if the room is read without "
                        "them", meeting.call_uuid)
        meeting.opened = True
        self._save(meeting)
        await self._post(meeting)
        meeting.poll = self._spawn(self._poll(meeting), f"meeting-poll-{meeting.call_uuid}")
        log.info("Call %s: the meeting is open", meeting.call_uuid)
        return True

    async def discard(self, call_uuid: str) -> None:
        """The call couldn't become a meeting: anyone rung is hung up, and it's forgotten. Nothing is recorded; the
        caller stays with Keeva, whose session records the call."""
        meeting = self.meetings.pop(call_uuid, None)
        if meeting is None:
            return
        meeting.ended_at = meeting.ended_at or _utcnow()  # a ring that hasn't started yet won't
        await self._stop_tasks(meeting)  # its rings, the presser's included: an answered leg is hung up
        await asyncio.gather(*(self._hang_up(p.channel) for p in meeting.people
                               if p.kind != "caller" and p.state == "in"))
        self._remove_state(call_uuid)
        log.info("Call %s: it didn't become a meeting", call_uuid)

    def call_finished(self, call_uuid: str, payload: dict) -> None:
        """The call's CallSession has finished (the caller left Keeva for the room): its record, kept for the
        meeting's."""
        meeting = self.meetings.get(call_uuid)
        if meeting is None:
            log.error("Call %s: its record came after its meeting was recorded without it", call_uuid)
            return
        meeting.call_payload = dict(payload)
        meeting.payload_ready.set()
        self._save(meeting)

    # ------------------------------------------------------------------ people

    async def ring(self, meeting: Meeting, target: Target, *, by: str, user_id: int | None, direct: bool) -> str:
        """Ring `target` into the room, asked first unless direct (the presser's own phone). user_id: the dashboard
        user who pressed; only the host's person is them. Returns "added", "no_answer" (Drop while it rang, too),
        "declined", "full" (the people limit, or 20 tries), "ended" (End, or the meeting given up, while it rang) or
        "failed" (a yes, or the presser's phone answering, but they never showed in the room: hung up)."""
        async with meeting.lock:
            if meeting.ended_at is not None:
                return "ended"
            if len(meeting.people) >= MAX_ATTEMPTS or meeting.count("in", "ringing") >= meeting.max_people:
                return "full"
            person = Person(id=secrets.token_hex(4), label=_short(target.label) or "Someone",
                            kind="staff" if target.kind == "host" else target.kind, dial=target.dial,
                            number=target.number if target.kind == "outside" else target.dial,
                            channel=str(uuid.uuid4()), added_by=_short(by) or None,
                            user_id=user_id if target.kind == "host" else None)
            meeting.people.append(person)
            # The ringing is a task of its own, so Drop, End and discard can stop it without stopping whoever asked
            # (for the presser's phone, the call's own task).
            asking = self._spawn(self._ask(meeting, person, target, by=by, direct=direct), "meeting-ring")
            meeting.rings[person.id] = asking
        try:
            self._save(meeting)
            await self._post(meeting)
            result = await asking
        except asyncio.CancelledError:
            if person.state == "ringing":
                person.state = "no_answer"
            if asyncio.current_task().cancelling():  # whoever asked is going: the call ended, the service stopping
                asking.cancel()
                self._save(meeting)
                raise
            result = "ended" if meeting.ended_at is not None else "no_answer"  # End or discard; else Drop
        finally:
            meeting.rings.pop(person.id, None)
        if result != "added" and person.state == "ringing":  # one the poll saw join stays joined: End hangs them up
            person.state = "no_answer" if result == "ended" else result
        log.info("Call %s: person %s (%s) %s", meeting.call_uuid, person.id, person.kind, result)
        self._save(meeting)
        await self._post(meeting)
        return result

    async def _ask(self, meeting: Meeting, person: Person, target: Target, *, by: str, direct: bool) -> str:
        """ring()'s ringing: their phone, the question, and their way into the room. "added", "no_answer",
        "declined" or "failed"."""
        answered = False
        try:
            summary = {**meeting.brief, "meeting": {"asked_by": _short(by)}}
            consult = self.consults.open_consult(meeting.call_uuid, summary, ask_notes=False,
                                                 settings=meeting.settings, caller_channel="", direct=direct)
            joined: list[ConsultResult] = []
            consult.on_bridge = joined.append  # /consult-result's yes: the dialplan ConfBridge()s the leg next
            try:
                answered = await self.rooms.ring_in(meeting.trunk, target.dial, meeting.room, consult.consult_id,
                                                    meeting.caller().label, channel_id=person.channel,
                                                    ring_timeout=meeting.ring_seconds or self.timing.ring_timeout)
                outcome = "no_answer"
                if answered:
                    outcome = await await_outcome(
                        consult, answered_at=time.monotonic(), timing=self.timing, who=f"person {person.id}",
                        on_missing=lambda: self._never_reached_the_consult(meeting, person))
            finally:
                self.consults.close_consult(consult.consult_id)  # their leg ends now, unless it's joining
            if outcome == ACCEPTED and joined:
                if await self._wait_in_room(meeting, person):
                    result = "added"
                else:
                    log.warning("Call %s: person %s said yes but never reached the room; hanging their leg up",
                                meeting.call_uuid, person.id)
                    await self._hang_up(person.channel)
                    result = "failed"
            elif direct and answered and not consult.started.is_set():
                # The presser's own phone answered, which is their yes, but its leg never reached the consult (most
                # likely no [keevah-meeting]; logged): it's hung up rather than left wherever it went.
                await self._hang_up(person.channel)
                result = "failed"
            else:  # a no, no answer, or a yes whose leg was gone before /consult-result (on_bridge never ran)
                result = "declined" if outcome in (DECLINED, ACCEPTED) else "no_answer"
        except asyncio.CancelledError:
            # Drop, End, discard, whoever asked going, or the service stopping. A phone still ringing stops (ring_in
            # hangs it up); a leg that answered is hung up, in case its yes is joining the room right now.
            if person.state == "ringing":
                person.state = "no_answer"
                if answered:
                    self._spawn(self._hang_up(person.channel), "meeting-hang-up")
            self._save(meeting)
            raise
        except Exception:
            log.exception("Call %s: ringing person %s into the meeting failed", meeting.call_uuid, person.id)
            if answered:
                await self._hang_up(person.channel)
            result = "failed"
        return result

    async def add(self, call_uuid: str, target: Target, *, by: str, user_id: int | None) -> str:
        """The dashboard's Add someone on a meeting in progress: ring() as a task of the registry, so the dashboard's
        request giving up doesn't stop it. "not_found" for a call that isn't a meeting here (or has ended); "busy"
        while it is still becoming one (the presser's phone ringing, the caller being moved in)."""
        meeting = self.meetings.get(call_uuid)
        if meeting is None or meeting.ended_at is not None:
            return "not_found"
        if not meeting.opened:
            return "busy"
        task = self._spawn(self.ring(meeting, target, by=by, user_id=user_id, direct=False), "meeting-add")
        await asyncio.wait({task})
        if task.cancelled():  # the service stopping
            return "ended"
        if task.exception() is not None:
            return "failed"  # logged by _spawn's watcher
        return task.result()

    async def drop(self, call_uuid: str, person_id: str, *, by: str, user_id: int | None) -> str:
        """Hang someone in the room up, or stop their phone ringing: "dropped", "not_found" (gone, or never there) or
        "failed". Dropping your own person (Leave) records that you left, not that you were dropped."""
        meeting = self.meetings.get(call_uuid)
        if meeting is None or not meeting.opened or meeting.ended_at is not None:
            return "not_found"
        person = next((p for p in meeting.people if p.id == person_id), None)
        if person is None:
            return "not_found"
        dropped_by = None if user_id is not None and person.user_id == user_id else _short(by) or None
        asking = meeting.rings.get(person.id)
        if person.state == "ringing" and asking is not None and not asking.done():
            person.dropped_by = dropped_by
            asking.cancel()  # its phone stops ringing, or its answered leg is hung up (_ask)
            await asyncio.wait({asking})
            if asking.cancelled() and person.state != "in":
                log.info("Call %s: person %s dropped while their phone rang", meeting.call_uuid, person.id)
                return "dropped"
            person.dropped_by = None  # they joined just before (dropped from the room below), or the ring ended
        if person.state != "in":
            return "not_found"
        session = meeting.notes_session
        if person.kind == "keeva" and session is not None and session.person is person:
            person.dropped_by = dropped_by
            # Her notes end as if she'd been asked in the room, and her leg hangs up.
            await self._stop_notes(meeting, session, "asked")
            return "dropped"
        if not await self._hang_up(person.channel):
            return "failed"
        if person.state != "in":  # they left on their own meanwhile
            return "dropped"
        person.state, person.left_at, person.dropped_by = "left", _utcnow(), dropped_by
        self._save(meeting)
        await self._post(meeting)
        log.info("Call %s: person %s %s", meeting.call_uuid, person.id, "dropped" if person.dropped_by else "left")
        return "dropped"

    async def end(self, call_uuid: str, *, by: str) -> str:
        """End meeting: phones still ringing stop, everyone in the room is hung up, and it's recorded."""
        meeting = self.meetings.get(call_uuid)
        if meeting is None or not meeting.opened or meeting.ended_at is not None:
            return "not_found"
        # Its own task, so the dashboard's request giving up halfway never leaves a meeting half ended.
        await asyncio.wait({self._spawn(self._close(meeting, "ended", by=by), "meeting-end")})
        return "ended"

    # ------------------------------------------------------------------ Keeva taking notes

    async def notes_on(self, call_uuid: str, *, by: str) -> NotesOn:
        """_start_notes. Whenever notes don't start (any answer but "started" or "already", or a failure) and nobody is
        taking them, notes_requested goes back off at once: nobody joining from then on hears the notice."""
        result: NotesOn = "unavailable"
        try:
            result = await self._start_notes(call_uuid, by=by)
            return result
        finally:
            meeting = self.meetings.get(call_uuid)
            if (result not in ("started", "already") and meeting is not None and meeting.notes_session is None
                    and meeting.notes_requested):
                meeting.notes_requested = False
                self._save(meeting)

    async def _start_notes(self, call_uuid: str, *, by: str) -> NotesOn:
        """Keeva joins the room as the note-taker (telephony/meeting_notes.py): her own leg (rooms.add_keeva), a person
        of kind "keeva" on the card and the record, and from now on everyone joining hears the notice first.

        "started" once her leg is in the room and her Live session is up; "already" while she's there; "off" when the
        organisation has meetings switched off; "unavailable" otherwise, never a silent start: no meeting here, no
        settings, no Live session, no notice recording to play (nobody would hear she's taking notes), Asterisk
        refusing her leg, or her leg not up in time (consult_bridge and connect_timeout). A leg that fails to come up
        is recorded as notes "failed"; the meeting carries on either way."""
        from telephony.meeting_notes import NotesSession  # it imports this module

        meeting = self.meetings.get(call_uuid)
        if meeting is None or not meeting.opened or meeting.ended_at is not None:
            return "unavailable"
        if meeting.notes_session is not None:
            return "already"
        try:
            config = await self.backend.get_config(meeting.tenant_id)
        except Exception:
            log.exception("Call %s: couldn't get the organisation's settings; notes not started", call_uuid)
            config = None
        if not isinstance(config, dict):
            log.error("Call %s: no settings for the organisation; notes not started", call_uuid)
            return "unavailable"
        if not config.get("meetings_enabled"):
            return "off"
        recording = await self._meeting_notice(call_uuid, config.get("meeting_notice_key"))
        if recording is None:
            return "unavailable"  # logged as an error
        if self.notes_bridge is None:
            log.error("Call %s: this service has no Live session for notes; notes not started", call_uuid)
            return "unavailable"
        if meeting.ended_at is not None:  # while the settings were read
            return "unavailable"
        if meeting.notes_session is not None:
            return "already"
        if len(meeting.people) >= MAX_ATTEMPTS:
            log.warning("Call %s: the meeting has had %d people; Keeva can't join it", call_uuid, MAX_ATTEMPTS)
            return "unavailable"
        try:
            bridge = self.notes_bridge(dict(config))
        except Exception:
            log.exception("Call %s: couldn't set up Keeva's Live session; notes not started", call_uuid)
            return "unavailable"
        # She always plays the notice as she joins. That everyone heard it as they joined (the dialplan's
        # /meeting-notice) is assumed, never checked: a join line without that step, a recording that failed to load or
        # an AudioSocket that never connected would leave people recorded without being told. An extra notice is
        # harmless; a missed one is not.
        name = _plain_name(config.get("receptionist_name")) or "Keeva"
        session = NotesSession(meeting, bridge, self, limit_seconds=notes_seconds(config), receptionist_name=name,
                               notice=recording, config=config)
        person = Person(id=secrets.token_hex(4), label=name, kind="keeva", dial=None, number=None, channel="",
                        added_by=_short(by) or None)
        session.person, session.notes_uuid = person, str(uuid.uuid4())
        meeting.people.append(person)
        meeting.notes_session, meeting.notes, meeting.notes_ended_reason = session, True, None
        # From now on everyone joining hears the notice as they join (the dialplan's /meeting-notice), with the key
        # just checked, in case the organisation's voice changed since the meeting began.
        meeting.notes_requested, meeting.notice_missed = True, False
        meeting.settings["meeting_notice_key"] = config["meeting_notice_key"]
        self.notes[session.notes_uuid] = session
        self._save(meeting)
        await self._post(meeting)
        try:
            person.channel = await self.rooms.add_keeva(meeting.room, session.notes_uuid)
        except Exception as exc:  # noqa: BLE001 - RoomError, or anything else: the meeting carries on without notes
            log.error("Call %s: Asterisk wouldn't put Keeva in the room (%s); the meeting carries on without notes",
                      call_uuid, type(exc).__name__)
            await session.stop("failed")
            return "unavailable"
        if session.reason is not None:  # her notes ended while Asterisk added her leg: it's up now, so hang it up
            await self._hang_up(person.channel)
            return "unavailable"
        if not await self._notes_up(meeting, person, session):
            log.warning("Call %s: Keeva's leg didn't come up in time; the meeting carries on without notes", call_uuid)
            await session.stop("failed")
            return "unavailable"
        meeting.notes_started_at = meeting.notes_started_at or _utcnow()
        self._save(meeting)
        await self._post(meeting)
        log.info("Call %s: Keeva is taking notes (asked by %s)", call_uuid, _short(by))
        return "started"

    def notes_on_task(self, call_uuid: str, *, by: str) -> asyncio.Task:
        """notes_on as the registry's own task, for a meeting started by phone: the call that asked for it ends as its
        caller moves into the room. Notes that don't start leave the meeting going, and nobody joining from then on
        hears the notice (notes_on turns notes_requested back off)."""
        async def take() -> NotesOn:
            try:
                return await self.notes_on(call_uuid, by=by)
            except Exception:
                log.exception("Call %s: Keeva's notes failed to start; the meeting carries on", call_uuid)
                return "unavailable"

        return self._spawn(take(), "meeting-notes")

    async def notes_off(self, call_uuid: str, *, by: str, reason: str = "asked") -> str:
        """Keeva stops taking notes and her leg hangs up; the meeting carries on. "stopped", or "not_found" when she
        isn't taking notes there. reason: how the record says notes ended (NOTES_ENDINGS; anything else is "asked")."""
        meeting = self.meetings.get(call_uuid)
        session = meeting.notes_session if meeting is not None else None
        if session is None:
            return "not_found"
        log.info("Call %s: %s stopped Keeva's notes", call_uuid, _short(by))
        await self._stop_notes(meeting, session, reason if reason in NOTES_ENDINGS else "asked")
        return "stopped"

    async def _stop_notes(self, meeting: Meeting, session: NotesSession, reason: str) -> bool:
        """session.stop(reason), waited for NOTES_STOP_SECONDS at most: a hang (her Live session or her socket never
        closing) mustn't block the meeting's end, its record or its email. True once she has stopped; after a timeout
        her stop carries on as a task of its own, and this logs and returns False."""
        stopping = self._spawn(session.stop(reason), "meeting-notes-stop")
        done, _ = await asyncio.wait({stopping}, timeout=NOTES_STOP_SECONDS)
        if not done:
            log.error("Call %s: Keeva's notes didn't stop within %d s; carrying on without waiting", meeting.call_uuid,
                      NOTES_STOP_SECONDS)
        return bool(done)

    async def _meeting_notice(self, call_uuid: str, key: str | None) -> bytes | None:
        """The meeting notice's recording, at 8 kHz; None (an error in the log) when it isn't ready, so notes don't
        start: people would be recorded without being told."""
        recording = None
        if key and self.notice_dir is not None:
            try:
                recording = await asyncio.to_thread(notice.load, key, self.notice_dir)
            except Exception:
                log.exception("Call %s: couldn't read the meeting notice recording", call_uuid)
        if recording is None:
            log.error("Call %s: the meeting notice recording isn't ready (%s), so Keeva can't take notes: nobody would "
                      "hear that she is. It's recorded at start-up and every hour.", call_uuid,
                      "no key in the settings" if not key else "no notice folder" if self.notice_dir is None
                      else "not recorded yet")
        return recording

    async def _notes_up(self, meeting: Meeting, person: Person, session: NotesSession) -> bool:
        """Keeva's leg in the room and her Live session up, within consult_bridge and connect_timeout."""
        deadline = time.monotonic() + self.timing.consult_bridge + self.timing.connect_timeout
        while session.reason is None and meeting.ended_at is None:
            if person.state == "ringing":
                members = await self._members(meeting)
                if members is not None and _seen(person, members):
                    person.state, person.joined_at = "in", person.joined_at or _utcnow()
            if person.state == "in" and session.connected.is_set():
                return True
            left = deadline - time.monotonic()
            if person.state == "left" or left <= 0:
                return False
            await asyncio.sleep(min(JOIN_CHECK_SECONDS, left))
        return False

    async def _notes_ended(self, session: NotesSession) -> None:
        """A notes session is over, however it ended (session.reason): her leg is hung up, the transcript kept for the
        record, and joiners from now on hear no notice."""
        meeting, person = session.meeting, session.person
        self.notes.pop(session.notes_uuid, None)  # a leg connecting late finds nothing
        if meeting.notes_session is session:  # else _close let go of it (it didn't stop in time) and kept its words
            meeting.notes_session = None
            meeting.notes_transcript.extend(session.transcript)
        meeting.notes_ended_reason = session.reason or "failed"
        meeting.notes_requested = False
        if person is not None and person.state in ("ringing", "in"):
            if person.channel:
                await self._hang_up(person.channel)
            person.state, person.left_at = ("left", _utcnow()) if person.state == "in" else ("failed", None)
        self._save(meeting)
        await self._post(meeting)
        log.info("Call %s: Keeva stopped taking notes (%s)", meeting.call_uuid, meeting.notes_ended_reason)

    # ------------------------------------------------------------------ the room

    async def _poll(self, meeting: Meeting) -> None:
        while meeting.ended_at is None:
            await asyncio.sleep(self.poll_seconds)
            try:
                await self._tick(meeting)
            except Exception:
                log.exception("Call %s: looking at the meeting's room failed; trying again", meeting.call_uuid)

    async def _tick(self, meeting: Meeting) -> None:
        were_in = [p for p in meeting.people if p.state == "in"]  # before the read: who joined during it is no leaver
        members = await self._members(meeting)
        if members is None:  # Asterisk couldn't say: unknown, not empty
            if time.monotonic() - meeting.posted_at >= self.heartbeat_seconds:
                await self._post(meeting)
            return
        now, changed = _utcnow(), False
        for person in meeting.people:
            if person.state == "ringing" and _seen(person, members):
                person.state, person.joined_at, changed = "in", person.joined_at or now, True
        caller = meeting.caller()
        if caller.state == "ringing":  # moved here but never seen, and the room is read without them: not there
            caller.state, changed = "failed", True
        for person in were_in:
            # Keeva's leg is her session's to follow (her notes end when it does): a list that doesn't show her Local
            # channel for a moment mustn't mark her gone while she takes notes.
            if person.kind != "keeva" and person.state == "in" and not _seen(person, members):
                person.state, person.left_at, changed = "left", now, True
        if changed:
            self._save(meeting)
        if changed or time.monotonic() - meeting.posted_at >= self.heartbeat_seconds:
            await self._post(meeting)
        if meeting.count("in") <= 1 and meeting.count("ringing") == 0:
            await self._close(meeting, "last_left")

    async def _wait_in_room(self, meeting: Meeting, person: Person) -> bool:
        """consult_bridge at most for `person` to show in the room (a yes's ConfBridge(), the caller's move)."""
        deadline = time.monotonic() + self.timing.consult_bridge
        while True:
            if person.state in ("in", "left"):  # the poll saw them join meanwhile (and maybe they're gone again)
                return True
            members = await self._members(meeting)
            if members is not None and _seen(person, members):
                person.state, person.joined_at = "in", person.joined_at or _utcnow()
                return True
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            await asyncio.sleep(min(JOIN_CHECK_SECONDS, left))

    async def _members(self, meeting: Meeting) -> list[RoomMember] | None:
        try:
            return await self.rooms.members(meeting.room)
        except Exception:
            log.exception("Call %s: couldn't read the meeting's room", meeting.call_uuid)
            return None

    async def _hang_up(self, channel: str) -> bool:
        try:
            return await self.rooms.hang_up(channel)
        except Exception:
            log.exception("Hanging up a meeting leg failed")
            return False

    def _never_reached_the_consult(self, meeting: Meeting, person: Person) -> None:
        if self._warned_no_meeting_context:
            log.info("Call %s: person %s answered, but their leg never reached the consult either", meeting.call_uuid,
                     person.id)
            return
        self._warned_no_meeting_context = True
        log.warning("Call %s: person %s answered, but their leg never reached the consult. Most likely Asterisk's "
                    "extensions.conf has no [keevah-meeting] context: copy it from asterisk/extensions.conf.example "
                    "and run 'asterisk -rx \"dialplan reload\"'. Until then people asked into a meeting hear silence "
                    "when they answer, and nobody is added.", meeting.call_uuid, person.id)

    # ------------------------------------------------------------------ the end, and the record

    async def _close(self, meeting: Meeting, reason: str, *, by: str | None = None) -> None:
        if meeting.ended_at is not None:
            return
        meeting.ended_at, meeting.end_reason, meeting.ended_by = _utcnow(), reason, _short(by) or None
        await self._stop_tasks(meeting)
        session = meeting.notes_session
        # First, so her transcript is whole before the record is made. One that hangs is let go: what she heard so far
        # is kept, and her leg is hung up below with everyone's.
        if session is not None and not await self._stop_notes(meeting, session, "meeting_ended") \
                and meeting.notes_session is session:
            meeting.notes_session = None
            meeting.notes_transcript.extend(session.transcript)
            meeting.notes_ended_reason = session.reason or "meeting_ended"
        staying = [p for p in meeting.people if p.state == "in"]
        # A caller nobody saw leave (never seen in the room at all) may still be in it: hung up too, best effort, so
        # nobody is left alone in a room.
        caller = meeting.caller()
        unseen = [caller] if caller.state not in ("in", "left") else []
        await asyncio.gather(*(self._hang_up(p.channel) for p in (*staying, *unseen)))
        for person in staying:
            person.state, person.left_at = "left", meeting.ended_at
        self._save(meeting)
        log.info("Call %s: the meeting ended (%s)", meeting.call_uuid, reason)
        self._spawn(self._deliver(meeting), "meeting-record")

    async def _stop_tasks(self, meeting: Meeting) -> None:
        """Its rings and its poll, except the task this runs in."""
        current = asyncio.current_task()
        tasks = [t for t in (*meeting.rings.values(), meeting.poll) if t is not None and t is not current]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _deliver(self, meeting: Meeting) -> None:
        """The meeting's record: the call's own record (waited for: it comes after its summary) with the meeting."""
        with suppress(TimeoutError):
            await asyncio.wait_for(meeting.payload_ready.wait(),
                                   self.timing.summary_timeout + PAYLOAD_EXTRA_SECONDS)
        payload = meeting.call_payload
        if payload is None:
            log.warning("Call %s: the call's own record never came; the meeting is recorded without it",
                        meeting.call_uuid)
            payload = {"call_uuid": meeting.call_uuid, "caller_id": "unknown", "disposition": "completed",
                       "started_at": _iso(meeting.started_at), "end_reason": "meeting"}
        ended = meeting.ended_at or _utcnow()
        try:
            started = _when(payload.get("started_at")) or meeting.started_at
        except (TypeError, ValueError):
            started = meeting.started_at
        record = {**payload, "kind": "meeting", "meeting": meeting.record(), "ended_at": _iso(ended),
                  "duration_seconds": max(0, int((ended - started).total_seconds()))}
        if meeting.notes_transcript:
            await self._add_notes(meeting, record, started)
        try:
            stored = await self.backend.ingest(meeting.tenant_id, record)
        except Exception:
            log.exception("Call %s: sending the meeting's record failed", meeting.call_uuid)
            stored = False
        try:
            if not stored and record.get("recording"):  # sealing the call's MBs of recording: off the event loop
                await asyncio.to_thread(self._dead_letter, meeting, record)
            elif not stored:
                self._dead_letter(meeting, record)
        finally:
            await self._post(meeting, status="ended")  # clears the dashboard even if the record was not accepted
        self._remove_state(meeting.call_uuid)
        if self.meetings.get(meeting.call_uuid) is meeting:
            del self.meetings[meeting.call_uuid]
        log.info("Call %s: meeting recorded (%s, %d people asked in)", meeting.call_uuid, meeting.end_reason,
                 len(meeting.people))

    async def _add_notes(self, meeting: Meeting, record: dict, started: datetime) -> None:
        """A meeting with notes: what the room said joins the call's transcript, and the meeting's own summary and
        action items replace the call's. Whatever goes wrong here, the record is stored: it is left as it was."""
        try:
            changes = await self._notes_changes(meeting, record, started)
        except Exception:
            log.exception("Call %s: adding the meeting's notes failed; its record is stored without them",
                          meeting.call_uuid)
            return
        record.update(changes)

    async def _notes_changes(self, meeting: Meeting, record: dict, started: datetime) -> dict:
        """What the notes change in the record: all of it or nothing. A summariser that fails leaves the call's own
        summary, and the transcript with the room's words still goes in."""
        entries = record.get("transcripts") if isinstance(record.get("transcripts"), list) else []
        earlier = [("Receptionist" if t.get("speaker") == "ai" else "Caller", t["text"]) for t in entries
                   if isinstance(t, dict) and isinstance(t.get("text"), str) and t["text"]]
        offset = max(0, int(((meeting.notes_started_at or started) - started).total_seconds() * 1000))
        # The ingest schema has a caller and an AI only: what the room said is the caller's side of the record.
        room = [{"speaker": "caller", "text": str(text)[:10000], "timestamp_ms": offset}
                for _, text in meeting.notes_transcript]
        changes = {"transcripts": [*entries, *room][:5000]}
        if self.meeting_summarizer is None:
            return changes
        transcript = [*earlier, *meeting.notes_transcript]
        attended = [p for p in meeting.record()["people"] if p["outcome"] == "joined" and p["kind"] != "keeva"]

        async def summarise():
            try:
                config = await self.backend.get_config(meeting.tenant_id)
            except Exception:  # the summary's language settings only; its defaults do
                config = None
            return await self.meeting_summarizer(transcript, attended, config if isinstance(config, dict) else {})

        try:
            summary, items = await asyncio.wait_for(summarise(), self.timing.summary_timeout)
        except Exception:
            log.exception("Call %s: the meeting's summary failed; its record is stored without one", meeting.call_uuid)
            return changes
        if summary:
            changes["ai_summary"] = str(summary)[:20000]
            changes["action_items"] = [str(i).strip()[:500] for i in items or [] if str(i).strip()][:50] or None
        return changes

    def _dead_letter(self, meeting: Meeting, record: dict) -> None:
        if self.dead_letter_dir is None:
            log.error("Call %s: the meeting's record could not be stored and was lost", meeting.call_uuid)
            return
        self.dead_letter_dir.mkdir(parents=True, exist_ok=True)
        path = self.dead_letter_dir / f"{meeting.call_uuid}{DEAD_LETTER_SUFFIX}"
        _write_private(path, encrypt_value(json.dumps({"tenant_id": meeting.tenant_id, "payload": record})))
        log.error("Call %s: the meeting's record was saved (encrypted) to %s for replay", meeting.call_uuid, path)

    async def _post(self, meeting: Meeting, *, status: str = "meeting") -> None:
        """The live card, once the meeting is open (until then the call's own session posts it). Best effort."""
        if status == "meeting" and (not meeting.opened or meeting.ended_at is not None):
            return  # once it has ended, a ring stopped late mustn't bring the card back
        update = {"call_uuid": meeting.call_uuid, "tenant_id": meeting.tenant_id, "status": status}
        if status == "meeting":
            update["meeting"] = meeting.live()
        meeting.posted_at = time.monotonic()
        try:
            await self.backend.post_live(update)
        except Exception:
            log.exception("Call %s: live update failed; the meeting carries on", meeting.call_uuid)

    # ------------------------------------------------------------------ state files, restarts

    def _path(self, call_uuid: str) -> Path:
        return self.store_dir / f"{call_uuid}{STATE_SUFFIX}"

    def _save(self, meeting: Meeting) -> None:
        if self.store_dir is None or self.meetings.get(meeting.call_uuid) is not meeting:
            return  # no state files, or a meeting discarded or recorded already: its file is gone and stays gone
        try:
            self.store_dir.mkdir(parents=True, exist_ok=True)
            _write_private(self._path(meeting.call_uuid), encrypt_value(json.dumps(meeting.to_dict())))
        except Exception:
            log.exception("Call %s: couldn't save the meeting's state; a restart now would lose it",
                          meeting.call_uuid)

    def _remove_state(self, call_uuid: str) -> None:
        if self.store_dir is None:
            return
        try:
            self._path(call_uuid).unlink(missing_ok=True)
        except OSError:
            log.exception("Call %s: couldn't remove the meeting's state file", call_uuid)

    async def resume(self) -> int:
        """At start-up: meetings whose room still has people in it carry on (their number is returned); those whose
        room emptied while the service was down are recorded as lost, and those that had ended are recorded."""
        if self.store_dir is None or not self.store_dir.is_dir():
            return 0
        resumed = 0
        for path in sorted(self.store_dir.glob(f"*{STATE_SUFFIX}")):
            try:
                meeting = Meeting.from_dict(json.loads(decrypt_value(path.read_text(encoding="utf-8"))))
            except Exception as exc:  # noqa: BLE001 - one unreadable file never stops the service starting
                log.error("Skipping the meeting state file %s: it can't be read (%s)", path.name, type(exc).__name__)
                continue
            if meeting.call_uuid not in self.meetings:
                resumed += await self._resume(meeting)
        return resumed

    async def _resume(self, meeting: Meeting) -> bool:
        self.meetings[meeting.call_uuid] = meeting
        meeting.payload_ready.set()  # the call's session is gone: its record came before the restart, or never will
        if meeting.ended_at is None:
            members = await self._members(meeting)
            now = _utcnow()
            for person in meeting.people:
                if person.state in ("ringing", "in") and members is not None and _seen(person, members):
                    person.state, person.joined_at = "in", person.joined_at or now
                elif person.state == "ringing":  # its ring went with the restart
                    person.state = "no_answer"
                elif person.state == "in" and members is not None:
                    person.state, person.left_at = "left", now
            for person in meeting.people:  # her notes session went with the restart: a leg still there is hung up
                if person.kind == "keeva" and person.state in ("ringing", "in"):
                    if person.channel:
                        await self._hang_up(person.channel)
                    person.state, person.left_at = ("left", now) if person.state == "in" else ("failed", None)
            if meeting.notes and meeting.notes_ended_reason is None:
                meeting.notes_ended_reason = "failed"
            # No notes session survives a restart (a leg still there was hung up above), nor one still starting:
            # nobody joining from now on hears the notice.
            meeting.notes_requested = meeting.notice_missed = False
            if members is not None and meeting.count("in") == 0:
                log.warning("Call %s: the meeting's room emptied while the service was down", meeting.call_uuid)
                meeting.ended_at, meeting.end_reason = now, "lost"
        if meeting.ended_at is not None:
            self._save(meeting)
            self._spawn(self._deliver(meeting), "meeting-record")
            return False
        meeting.opened = True  # its room has people in it, or Asterisk can't say yet: the poll will see
        self._save(meeting)
        await self._post(meeting)
        meeting.poll = self._spawn(self._poll(meeting), f"meeting-poll-{meeting.call_uuid}")
        log.info("Call %s: meeting resumed after a restart", meeting.call_uuid)
        return True

    async def stop(self) -> None:
        """Shutting down: rings, polls and records waiting for the call's stop here, and the state files stay for
        resume(). The rooms themselves carry on in Asterisk."""
        while self._tasks:
            tasks = list(self._tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def _spawn(self, coro, name: str) -> asyncio.Task:
        task = asyncio.create_task(coro, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._finished)
        return task

    def _finished(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("Meeting task %s failed", task.get_name(), exc_info=task.exception())
