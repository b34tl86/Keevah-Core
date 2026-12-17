"""Meeting rooms: ConfBridge on Keevah's own Asterisk, over AMI. See [keevah-meeting] in asterisk/extensions.conf.example.

A meeting is one ConfBridge room named keevah-<call uuid>. People get into it two ways:
1. ring_in(): a synchronous AMI Originate of PJSIP/<number>@<trunk> into [keevah-meeting], the same way a warm transfer
   rings a colleague. The leg answers, the AI asks it (AGI /consult) and only on a yes does the dialplan ConfBridge() it.
2. move_in(): a live channel (the caller, or the staff member's own leg) is AMI-Redirected into [keevah-meeting],join.
members() and rooms() read the rooms back (ConfbridgeList, ConfbridgeListRooms), which needs "reporting" in the AMI
user's write permission (asterisk/manager.conf.example). A failed read is None, never an empty room.
"""
import asyncio
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from backend.services.ami_service import AmiClient, AmiError
from telephony.warm_transfer import _EXTENSION, _SAFE_TOKEN

log = logging.getLogger(__name__)

MEETING_CONTEXT = "keevah-meeting"
ROOM_VARIABLE = "KEEVAH_MEETING_ROOM"
NOTES_VARIABLE = "_KEEVAH_NOTES_UUID"  # the underscore makes it inheritable: the other half of the Local channel reads ${KEEVAH_NOTES_UUID}
ROOM_PREFIX = "keevah-"
_NO_ROOM = ("no active conferences", "no conference by that name")


def room_name(call_uuid: str) -> str:
    return f"{ROOM_PREFIX}{call_uuid}"


def room_call_uuid(room: str) -> str | None:
    """The call a room belongs to, or None for a room that isn't one of Keevah's."""
    if not room.startswith(ROOM_PREFIX):
        return None
    return room[len(ROOM_PREFIX):] or None


class RoomError(Exception):
    """Asterisk would not do what a room needs (an Originate refused, AMI down, or an unsafe value)."""


@dataclass(frozen=True)
class RoomMember:
    channel: str
    uniqueid: str  # "" when Asterisk's event doesn't carry it; the registry also matches by channel
    number: str
    name: str


class Rooms(Protocol):
    async def ring_in(self, trunk: str, dial: str, room: str, consult_id: str, label: str, *, channel_id: str,
                      ring_timeout: int | None = None) -> bool: ...

    async def move_in(self, channel: str, room: str) -> bool: ...

    async def add_keeva(self, room: str, notes_uuid: str) -> str: ...

    async def members(self, room: str) -> list[RoomMember] | None: ...

    async def hang_up(self, channel: str) -> bool: ...

    async def rooms(self) -> list[str] | None: ...


class AsteriskRooms:
    def __init__(self, ami_factory: Callable[[], AmiClient], *, ring_timeout: int = 25) -> None:
        self._ami = ami_factory
        self.ring_timeout = ring_timeout
        self._closing: set[asyncio.Task] = set()
        self._warned: set[tuple[str, str]] = set()  # (cause, room) already explained in the log

    async def ring_in(self, trunk: str, dial: str, room: str, consult_id: str, label: str, *, channel_id: str,
                      ring_timeout: int | None = None) -> bool:
        """Ring `dial` (digits, as the trunk takes them) into [keevah-meeting] under the AMI channel id `channel_id`.
        True = the leg answered (it then reaches AGI /consult with KEEVAH_CONSULT_ID); False = no answer, a refused
        Originate or an unsafe value. If the caller gives up while it rings (CancelledError) the leg is hung up in the
        background, as a warm transfer's is, and the cancellation goes on."""
        ring = ring_timeout or self.ring_timeout
        if not _EXTENSION.match(dial) or not all(v and _SAFE_TOKEN.match(v)
                                                 for v in (trunk, room, consult_id, channel_id)):
            log.error("Refusing to ring %r via %r into %r: unsafe or missing value", dial, trunk, room)
            return False
        # Letters, digits and a little punctuation only: no quotes, <>, or line breaks in the CallerID field.
        label = "".join(c for c in label if c.isalnum() or c in " .'-+")[:30].strip()
        ami = self._ami()
        try:
            await ami.__aenter__()
        except (AmiError, OSError, TimeoutError):
            log.exception("AMI unavailable; cannot ring %s into a meeting", dial)
            return False
        try:
            await ami.action(
                "Originate",
                _timeout=ring + 10,
                Channel=f"PJSIP/{dial}@{trunk}",
                Context=MEETING_CONTEXT, Exten="s", Priority="1",
                Timeout=str(ring * 1000),
                CallerID=f'"Meeting: {label}"',
                Variable=f"KEEVAH_CONSULT_ID={consult_id},{ROOM_VARIABLE}={room}",
                ChannelId=channel_id,
            )
        except (AmiError, OSError, TimeoutError) as exc:
            if "does not exist" in str(exc).lower():  # Asterisk checks the context before it dials: nobody rang at all
                self._warn_once("context", room, "Nobody can be rung into a meeting: Asterisk has no [keevah-meeting] "
                                                 "context. Copy it from asterisk/extensions.conf.example into "
                                                 "extensions.conf, then run: asterisk -rx \"dialplan reload\" "
                                                 "(check it with: asterisk -rx \"dialplan show keevah-meeting\")")
            else:
                log.info("%s did not answer the meeting call", dial)
            answered = False
        except asyncio.CancelledError:
            self._in_background(self.hang_up(channel_id))  # Asterisk rings on regardless
            raise
        else:
            answered = True
        finally:
            self._in_background(ami.__aexit__(None, None, None))
        return answered

    async def move_in(self, channel: str, room: str) -> bool:
        """Put a live channel into the room: set KEEVAH_MEETING_ROOM on it, then AMI Redirect to [keevah-meeting],join."""
        if not all(v and _SAFE_TOKEN.match(v) for v in (channel, room)):
            log.error("Cannot move %r into %r", channel, room)
            return False
        try:
            async with self._ami() as ami:
                await ami.action("Setvar", Channel=channel, Variable=ROOM_VARIABLE, Value=room)
                await ami.action("Redirect", Channel=channel, Context=MEETING_CONTEXT, Exten="join", Priority="1")
        except (AmiError, OSError, TimeoutError):
            log.exception("AMI could not move %s into %s", channel, room)
            return False
        return True

    async def add_keeva(self, room: str, notes_uuid: str) -> str:
        """Put Keeva in the room as a leg of her own: a Local channel that runs ConfBridge on one half and, on the other,
        [keevah-meeting],keeva (AudioSocket to the notes session registered under `notes_uuid`). Returns the leg's
        channel id (what hang_up takes). Raises RoomError when AMI is down or refuses."""
        if not all(v and _SAFE_TOKEN.match(v) for v in (room, notes_uuid)):
            raise RoomError(f"Refusing to add Keeva to {room!r}: unsafe or missing value")
        channel_id = str(uuid.uuid4())
        try:
            async with self._ami() as ami:
                await ami.action(
                    "Originate",
                    Channel=f"Local/keeva@{MEETING_CONTEXT}/n",
                    Application="ConfBridge", Data=room,
                    Variable=f"{NOTES_VARIABLE}={notes_uuid}",
                    ChannelId=channel_id,
                )
        except (AmiError, OSError, TimeoutError) as exc:
            raise RoomError(f"Asterisk would not put Keeva in {room}: {exc}") from exc
        return channel_id

    async def members(self, room: str) -> list[RoomMember] | None:
        """Who is in the room: [] for a room nobody is in (or that is gone), None when Asterisk couldn't say."""
        if not room or not _SAFE_TOKEN.match(room):
            return None
        try:
            async with self._ami() as ami:
                events = await ami.action_list("ConfbridgeList", Conference=room)
        except AmiError as exc:
            if _no_room(exc):
                return []
            self._warn_unreadable(room, exc)
            return None
        except (OSError, TimeoutError):
            log.warning("Could not read meeting room %s: AMI unavailable", room)
            return None
        # Field names as Asterisk 20's ConfbridgeList event gives them. Confirm them on a real Asterisk 20 before
        # release (the meetings ledger lists it): a missing Uniqueid is "" and the registry then matches by Channel.
        return [RoomMember(channel=e.get("Channel", ""), uniqueid=e.get("Uniqueid", ""),
                           number=e.get("CallerIDNum", ""), name=e.get("CallerIDName", "")) for e in events]

    async def hang_up(self, channel: str) -> bool:
        if not channel or not _SAFE_TOKEN.match(channel):
            log.error("Cannot hang up %r", channel)
            return False
        try:
            async with self._ami() as ami:
                await ami.action("Hangup", Channel=channel)
        except (AmiError, OSError, TimeoutError):
            log.warning("Could not hang up %s", channel)
            return False
        return True

    async def rooms(self) -> list[str] | None:
        """The names of Keevah's open rooms ([] when none), None when Asterisk couldn't say."""
        try:
            async with self._ami() as ami:
                events = await ami.action_list("ConfbridgeListRooms")
        except AmiError as exc:
            if _no_room(exc):
                return []
            self._warn_unreadable("", exc)
            return None
        except (OSError, TimeoutError):
            log.warning("Could not list meeting rooms: AMI unavailable")
            return None
        names = (e.get("Conference", "") for e in events)
        return [n for n in names if n.startswith(ROOM_PREFIX)]

    def _warn_unreadable(self, room: str, exc: AmiError) -> None:
        """Why a room can't be read, once per room for the two causes an installation can fix."""
        message = str(exc).lower()
        if "permission denied" in message:
            self._warn_once("reporting", room, "Asterisk won't show meeting rooms: add reporting to write in the "
                                               "Keevah user's manager.conf, then run: asterisk -rx \"manager reload\"")
        elif "unknown command" in message:  # Asterisk's "Invalid/unknown command": no such AMI action
            self._warn_once("confbridge", room, "Asterisk has no ConfBridge, so nobody can join a meeting's room: "
                                                "app_confbridge isn't loaded. Check with: asterisk -rx \"module show "
                                                "like confbridge\", then load it: asterisk -rx \"module load "
                                                "app_confbridge.so\"")
        else:
            log.warning("Could not read meeting room %s: %s", room or "list", exc)

    def _warn_once(self, cause: str, room: str, warning: str) -> None:
        if (cause, room) not in self._warned:
            self._warned.add((cause, room))
            log.warning(warning)

    def _in_background(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)


def _no_room(exc: AmiError) -> bool:
    message = str(exc).lower()
    return any(text in message for text in _NO_ROOM)
