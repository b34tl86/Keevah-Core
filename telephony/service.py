"""Glues Asterisk's two connections for a call together.

1. Dialplan runs AGI(agi://.../session,<tenant_id>)  -> register(): fetch tenant config, mint CALL_UUID. A test
   call from Setup carries a one-off token (KEEVAH_TEST), claimed with the backend here; a refused claim (the
   route brought it to another organisation), or one that can't be made after a second try, is hung up. Every other
   call is screened first (spam blocking, issue #35): a blocked caller is hung up on, sent to the fallback extension,
   or played a short recorded message, and never reaches the AI.
2. Dialplan runs AudioSocket(${CALL_UUID},...)       -> handle_audiosocket(): look the call up, run it, opening with
   the AI notice's recording (or, when it is missing, with the AI told to say the notice itself).
3. Dialplan runs AGI(agi://.../ended,${CALL_UUID})   -> call_ended(): did the AI end it on purpose? If not
   (we crashed, restarted, or a fallback redirect failed), the dialplan rings the fallback extension.

A warm transfer's colleague leg ([keevah-consult], telephony/consult.py) comes through the same two listeners:
AGI /consult (consult_started) gives it an AudioSocket UUID, the AudioSocket runs a ConsultSession, and AGI
/consult-result (consult_result) says whether to Bridge the caller in. Its consult is opened and closed by the
caller's CallSession (open_consult / close_consult), so it never outlives the caller's call.

Meetings (#57): Add someone on the dashboard turns a call Keeva is handling into a ConfBridge room (the CallSession,
then telephony/meetings.py's MeetingRegistry, which owns it from then on). Its people's legs use the same consults.
"""
import asyncio
import logging
import re
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path

from telephony import notice
from telephony.audio import FRAME_BYTES
from telephony.audiosocket import KIND_AUDIO, KIND_HANGUP, KIND_UUID, encode_frame, parse_uuid, read_frame
from telephony.call_session import CallContext, CallSession, Summarizer, Timing, Transferer
from telephony.waiting import FADE_FRAMES, WaitingAudio, hold_tone_player
from telephony.consult import ACCEPTED, DECLINED, ConsultContext, ConsultResult, ConsultSession
from telephony.control import serve_control
from telephony.fastagi import HANGUP, TEST_TOKEN_KEY, serve_fastagi
from telephony.meetings import MeetingRegistry, Target
from telephony.rooms import Rooms, room_call_uuid
from telephony.staff_calls import UNAVAILABLE, match_call

log = logging.getLogger(__name__)

PENDING_TTL_SECONDS = 60  # AudioSocket follows the AGI step within milliseconds
MARK_TIMEOUT_SECONDS = 3  # the longest a colleague's yes waits for the caller to be marked (end_after_bridge)
UUID_FRAME_TIMEOUT = 5.0
_TRUNK_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
SHUTDOWN_GRACE_SECONDS = 20.0   # let short calls finish naturally on restart
SHUTDOWN_FINISH_SECONDS = 30.0  # then: fallback transfer + summary + ingest per remaining call
SHUTDOWN_ENDED_QUERY_SECONDS = 2.0  # then: let the dialplan collect "the AI hung up" for calls just ended
CLAIM_RETRY_SECONDS = 0.3  # before asking the backend about a test call a second time
# A consult lasts the ring time plus about 45 s at most, and its call closes it; this only catches what nothing closed.
CONSULT_TTL_SECONDS = 600
WAITING_TEST_SECONDS = 45.0  # a waiting audio test call's length, unless the backend says otherwise


async def _until_hang_up(reader: asyncio.StreamReader) -> None:
    """Returns when the far end hangs up (or the connection closes); everything else it sends is ignored."""
    while True:
        frame = await read_frame(reader)
        if frame is None or frame[0] == KIND_HANGUP:
            return


class TelephonyService:
    def __init__(self, backend, bridge_factory: Callable[[dict], object], transferer: Transferer,
                 summarizer: Summarizer, *, timing: Timing = Timing(), dead_letter_dir: Path | None = None,
                 notice_dir: Path | None = None, waiting_dir: Path | None = None,
                 consult_bridge_factory: Callable[[ConsultContext], object] | None = None,
                 rooms: Rooms | None = None, meetings_dir: Path | None = None,
                 notes_bridge_factory: Callable[[dict], object] | None = None,
                 meeting_summarizer: Callable[..., Awaitable[object]] | None = None) -> None:
        """bridge_factory gets the call's settings plus caller_number, caller_name and notice_played (False: the AI
        must say the notice). notice_dir: where the backend keeps the AI notice recordings (AI_NOTICE_DIR), and the
        spoken waiting messages; waiting_dir: its waiting audio uploads (WAITING_AUDIO_DIR).
        consult_bridge_factory: the Live session for a warm transfer's colleague leg (none: every consult declines).
        rooms: Asterisk's ConfBridge rooms (telephony/rooms.py), for meetings (none: no call can become one).
        meetings_dir: each meeting's state, so a restart carries it on (none: a restart loses the meetings).
        notes_bridge_factory: Keeva's Live session as a meeting's note-taker, from the organisation's settings (none:
        notes can't be switched on). meeting_summarizer: the summary and action items of a meeting with notes (none:
        its record has none)."""
        self.backend = backend
        self.bridge_factory = bridge_factory
        self.transferer = transferer
        self.summarizer = summarizer
        self.timing = timing
        self.dead_letter_dir = dead_letter_dir
        self.notice_dir = notice_dir
        # What callers hear while they wait (WAITING_AUDIO_DIR's uploads, and spoken messages beside the notices).
        self.waiting = WaitingAudio(waiting_dir, notice_dir)
        self.consult_bridge_factory = consult_bridge_factory
        self.consults: dict[str, ConsultContext] = {}  # consult_id -> its warm transfer's question to a colleague
        self._consult_audio: dict[str, tuple[ConsultContext, float]] = {}  # leg AudioSocket UUID -> (consult, when)
        self._notice_audio: dict[str, tuple[bytes, float]] = {}  # a meeting notice's AudioSocket UUID -> (audio, when)
        self._direct_audio: dict[str, float] = {}  # a takeover leg's AudioSocket UUID -> when; closed at once
        self.sessions: dict[str, CallSession] = {}  # call_uuid -> the call in progress, for commands from the dashboard
        # Calls that became meetings (#57): their legs use this service's consults, and a record the backend didn't
        # take is kept with the calls'.
        self.meetings = MeetingRegistry(rooms, self, backend, timing=timing, store_dir=meetings_dir,
                                        dead_letter_dir=dead_letter_dir, notice_dir=notice_dir,
                                        notes_bridge=notes_bridge_factory,
                                        meeting_summarizer=meeting_summarizer) if rooms is not None else None
        self.pending: dict[str, CallContext] = {}
        self._registered_at: dict[str, float] = {}
        self._hung_up: dict[str, float] = {}  # calls the AI ended on purpose, until the dialplan asks
        self._active: set[asyncio.Task] = set()
        self._agi_server: asyncio.Server | None = None
        self._stopping = False

    async def register(self, env: dict[str, str]) -> dict[str, str]:
        # A test call's route isn't confirmed until its claim is, and the dialplan's fallback rings the fallback
        # extension of whichever organisation's route ran: so until then, every way out hangs a test call up.
        token = env.get(TEST_TOKEN_KEY)
        unconfirmed = {HANGUP: "1"} if token else {}
        if self._stopping:
            log.warning("Shutting down: new call %s", "hung up (an unconfirmed test call)" if token
                        else "left to the dialplan's fallback extension")
            return unconfirmed
        try:
            tenant_id = int(env.get("agi_arg_1", ""))
        except ValueError:
            log.error("AGI call without a numeric tenant id argument: %r", env.get("agi_arg_1"))
            return unconfirmed
        call_uuid = str(uuid.uuid4())
        if token:
            claim = await self.backend.claim_test_call(token, tenant_id, call_uuid)
            if claim is None:  # asked again for the same call; the backend accepts a repeat of a claim it took
                await asyncio.sleep(CLAIM_RETRY_SECONDS)
                claim = await self.backend.claim_test_call(token, tenant_id, call_uuid)
            if claim is None:
                # Unconfirmed, the call mustn't reach a receptionist: its route might be another organisation's.
                log.error("Call %s: couldn't confirm its test call with the backend (asked twice); hanging up",
                          call_uuid)
                return {HANGUP: "1"}
            if not claim.get("ok"):
                log.warning("Call %s: test call refused for tenant %s (%s); hanging up", call_uuid, tenant_id,
                            str(claim.get("reason") or "no reason given")[:200])
                return {HANGUP: "1"}
            log.info("Call %s is a test call for tenant %s", call_uuid, tenant_id)
        # Spam and robocall blocking (issue #35): decided before anything else, so a blocked caller never reaches the
        # AI. A test call is never screened.
        screened = None if token else await self._screen(tenant_id, call_uuid, env)
        if screened is not None and screened.get("action") != "message":
            extension = screened.get("fallback_extension") if screened.get("action") == "fallback" else None
            log.info("Call %s for tenant %s blocked: %s", call_uuid, tenant_id,
                     f"to the fallback extension {extension}" if extension else "hung up")
            return {"FALLBACK_EXT": str(extension)} if extension else {HANGUP: "1"}
        # With the caller ID, so the settings say whether it's a returning caller (issue #41); a test call is never one.
        config = await self.backend.get_config(tenant_id, caller=None if token else env.get("agi_callerid") or None)
        if config is None:
            if screened is not None:
                return {HANGUP: "1"}  # blocked: no settings means no message to play, never the fallback
            return {}  # a confirmed test call is this organisation's: its own fallback is right
        if screened is not None:
            log.info("Call %s for tenant %s blocked: playing the blocked-caller message", call_uuid, tenant_id)
            config = {**config, "blocked_message": screened.get("message_key") or ""}
        if token and isinstance(claim.get("waiting_test"), dict):
            # A test of the waiting audio (Settings -> Waiting audio): it plays, then hangs up; no receptionist.
            config = {**config, "waiting_test": claim["waiting_test"]}
        self._prune()
        trunk = env.get("agi_arg_2", "")
        if trunk and not _TRUNK_NAME.match(trunk):
            log.error("Ignoring unsafe trunk name %r; warm transfers disabled for this call", trunk)
            trunk = ""
        caller_id, caller_name = env.get("agi_callerid", ""), env.get("agi_calleridname", "")
        found = match_call(config, caller_id, caller_name)
        self.pending[call_uuid] = CallContext(
            call_uuid=call_uuid, tenant_id=tenant_id, caller_id=caller_id,
            channel=env.get("agi_channel", ""), config=config,
            started_at=datetime.now(timezone.utc).replace(tzinfo=None), trunk=trunk,
            caller_name=caller_name, staff_match=found,
        )
        self._registered_at[call_uuid] = time.monotonic()
        log.info("Call %s registered for tenant %s from %s (staff: %s)", call_uuid, tenant_id, caller_id,
                 found.describe())
        # Exactly what Asterisk passed, so a caller ID that only sometimes matches can be seen for what it was.
        log.debug("Call %s caller ID %r, name %r (digits %r): %s", call_uuid, caller_id, caller_name, found.number,
                  found.describe())
        if found.status == UNAVAILABLE:
            log.warning("Call %s: the settings came without a staff list, so nobody can be recognised by extension",
                        call_uuid)
        variables = {"CALL_UUID": call_uuid}
        if config.get("ai_fallback_extension"):
            variables["FALLBACK_EXT"] = config["ai_fallback_extension"]
        return variables

    async def _screen(self, tenant_id: int, call_uuid: str, env: dict[str, str]) -> dict | None:
        """The backend's answer for a blocked caller ({"action", "message_key", "fallback_extension"}); None to let
        the call go ahead: not blocked, or the backend couldn't say (a backend older than blocking, a fake in tests)."""
        screen = getattr(self.backend, "screen_call", None)
        if screen is None:
            return None
        try:
            answer = await screen(tenant_id, call_uuid, env.get("agi_callerid", ""), env.get("agi_calleridname", ""))
        except Exception:
            log.exception("Call %s: screening failed; letting the call through", call_uuid)
            return None
        return answer if isinstance(answer, dict) and answer.get("blocked") is True else None

    def _prune(self) -> None:
        now = time.monotonic()
        cutoff = now - PENDING_TTL_SECONDS
        for call_uuid in [u for u, t in self._registered_at.items() if t < cutoff]:
            self.pending.pop(call_uuid, None)
            self._registered_at.pop(call_uuid, None)
        for call_uuid in [u for u, t in self._hung_up.items() if t < cutoff]:
            del self._hung_up[call_uuid]  # the caller had hung up too, so the dialplan never asked
        for audio_uuid in [u for u, (c, t) in self._consult_audio.items() if t < cutoff or c.closed]:
            del self._consult_audio[audio_uuid]
        for audio_uuid in [u for u, t in self._direct_audio.items() if t < cutoff]:
            del self._direct_audio[audio_uuid]
        for audio_uuid in [u for u, (_, t) in self._notice_audio.items() if t < cutoff]:
            del self._notice_audio[audio_uuid]
        for consult_id in [i for i, c in self.consults.items() if c.created_at < now - CONSULT_TTL_SECONDS]:
            self.close_consult(consult_id)

    # ------------------------------------------------------------------ warm transfers: the colleague's leg

    def open_consult(self, call_uuid: str, summary: dict, *, ask_notes: bool, settings: dict,
                     caller_channel: str = "", direct: bool = False) -> ConsultContext:
        """A warm transfer's question to a colleague, for the caller's CallSession. Its consult_id is single use.
        direct: a takeover from the dashboard, where answering is the yes (no AI conversation on the leg)."""
        self._prune()
        consult = ConsultContext(secrets.token_urlsafe(16), call_uuid, summary, ask_notes=ask_notes, settings=settings,
                                 caller_channel=caller_channel, direct=direct)
        self.consults[consult.consult_id] = consult
        return consult

    def close_consult(self, consult_id: str) -> None:
        """The caller's side is done with it: its leg ends, and a leg that answers later is hung up."""
        consult = self.consults.pop(consult_id, None)
        if consult is not None:
            consult.close()

    async def consult_started(self, env: dict[str, str]) -> dict[str, str]:
        """AGI /consult: the colleague answered. Their leg's AudioSocket UUID, once per consult. An unknown, used or
        expired consult (the caller has gone) hangs the leg up before anyone hears anything."""
        self._prune()
        consult = self.consults.get(env.get("agi_arg_1", ""))
        if consult is None or consult.closed or consult.started.is_set():
            log.warning("A colleague's leg asked for an unknown, finished or already started consult; hanging it up")
            return {HANGUP: "1"}
        consult.started.set()
        audio_uuid = str(uuid.uuid4())
        if consult.direct:
            # A takeover: answering is the yes. The leg's AudioSocket is closed at once (nothing to say), and
            # /consult-result then bridges the caller in.
            consult.settle(ConsultResult(ACCEPTED))
            self._direct_audio[audio_uuid] = time.monotonic()
            log.info("Call %s: the colleague answered; putting the caller through", consult.call_uuid)
            return {"KEEVAH_CONSULT_UUID": audio_uuid}
        self._consult_audio[audio_uuid] = (consult, time.monotonic())
        log.info("Call %s: the colleague answered the warm transfer", consult.call_uuid)
        return {"KEEVAH_CONSULT_UUID": audio_uuid}

    async def consult_result(self, env: dict[str, str]) -> dict[str, str]:
        """AGI /consult-result, once the colleague's audio has ended: "accept" Bridges the caller in (ConsultContext.
        finish); anything else hangs the colleague's leg up. Single use."""
        consult = self.consults.pop(env.get("agi_arg_1", ""), None)
        answer = consult.finish() if consult is not None else "decline"
        if consult is not None:
            log.info("Call %s: the colleague's leg %s", consult.call_uuid,
                     "is putting the caller through" if answer == "accept" else "is hung up")
        if answer == "accept" and consult.caller_channel and self.transferer is not None:
            # Before the dialplan's Bridge(): when the colleague hangs up first, Asterisk puts the caller back in their
            # dialplan, which must hang up rather than ring the fallback extension. A failure is logged and the caller
            # is still put through.
            try:
                async with asyncio.timeout(MARK_TIMEOUT_SECONDS):
                    await self.transferer.end_after_bridge(consult.caller_channel)
            except TimeoutError:
                log.warning("Call %s: Asterisk was slow to mark the caller to hang up after the transfer",
                            consult.call_uuid)
        return {"KEEVAH_CONSULT_RESULT": answer}

    async def meeting_notice(self, env: dict[str, str]) -> dict[str, str]:
        """AGI /meeting-notice, for a leg about to join a meeting's room: KEEVAH_NOTICE_UUID, the AudioSocket that plays
        the fixed notice, only when notes were asked for before it joined and the recording is there. Otherwise nothing
        is set and the leg joins in silence; a recording that isn't there or can't be read marks the notice missed, so
        Keeva plays it in the room. She also plays it whenever she joins."""
        meeting = None
        if self.meetings is not None and (call_uuid := room_call_uuid(env.get("agi_arg_1", ""))):
            meeting = self.meetings.meetings.get(call_uuid)
        key = meeting.settings.get("meeting_notice_key") if meeting is not None else None
        if meeting is None or not meeting.notes_requested:
            return {}
        recording = None
        if key and self.notice_dir:
            try:
                recording = await asyncio.to_thread(notice.load, key, self.notice_dir)
            except Exception:  # a failure plays nothing to this leg, so Keeva must play it (notice_missed below)
                log.exception("Call %s: couldn't read the meeting notice recording", meeting.call_uuid)
        if recording is None:
            # Keeva, if she's in the room (or when she joins), plays it herself (telephony/meeting_notes.py).
            meeting.notice_missed = True
            log.error("Call %s: the meeting notice recording isn't available (%s); the leg joins without it",
                      meeting.call_uuid, "no key" if not key else "no notice folder" if self.notice_dir is None
                      else "not recorded")
            return {}
        self._prune()
        audio_uuid = str(uuid.uuid4())
        self._notice_audio[audio_uuid] = (recording, time.monotonic())
        return {"KEEVAH_NOTICE_UUID": audio_uuid}

    async def _play_meeting_notice(self, audio: bytes, writer: asyncio.StreamWriter,
                                   reader: asyncio.StreamReader) -> None:
        """The meeting notice to the leg that is about to join, then the socket closes and the dialplan carries on."""
        gone = asyncio.create_task(_until_hang_up(reader))
        loop = asyncio.get_running_loop()
        tick = self.timing.frame_interval
        next_tick = loop.time()
        try:
            for start in range(0, len(audio), FRAME_BYTES):
                if gone.done():
                    break
                next_tick += tick
                await asyncio.sleep(max(0.0, next_tick - loop.time()))
                writer.write(encode_frame(KIND_AUDIO, audio[start:start + FRAME_BYTES].ljust(FRAME_BYTES, b"\x00")))
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            gone.cancel()

    async def _run_consult(self, consult: ConsultContext, reader: asyncio.StreamReader,
                           writer: asyncio.StreamWriter) -> None:
        if consult.closed:
            log.info("Call %s: the colleague's leg connected after the caller's side had finished", consult.call_uuid)
            return
        try:
            bridge = self.consult_bridge_factory(consult) if self.consult_bridge_factory else None
        except Exception:
            log.exception("Call %s: couldn't set up the colleague's AI conversation", consult.call_uuid)
            bridge = None
        if bridge is None:
            consult.settle(ConsultResult(DECLINED))  # couldn't start: counted as declined
            return
        task = asyncio.current_task()
        self._active.add(task)
        try:
            await ConsultSession(consult, bridge, reader, writer, timing=self.timing).run()
        finally:
            self._active.discard(task)

    async def put_through(self, call_uuid: str, extension: str, by: str, reason: str) -> str:
        """A command from the dashboard (telephony/control.py): put this call in progress through to `extension`.
        "not_found" when the call isn't here (it ended, or another server has it)."""
        session = self.sessions.get(call_uuid)
        if session is None or self._stopping:
            return "not_found"
        # The call's own task, which the call ending cancels: a bridged caller closes the call.
        task = session.put_through_task(extension, by=by, reason=reason)
        await asyncio.wait({task})
        if task.cancelled():
            return "put_through" if session.transferred_to == extension else "ended"
        if task.exception() is not None:
            log.error("Call %s: putting it through to %s failed", call_uuid, extension, exc_info=task.exception())
            return "failed"
        return task.result()

    # ------------------------------------------------------------------ meetings (#57): the dashboard's commands

    async def meeting_add(self, cmd: dict) -> str:
        """Add someone (control.py's validated meeting_add) to the call's meeting. A call Keeva is handling first
        becomes one, with the presser's own phone (host_extension; without it "no_extension"). The registry's word for
        the person added, or the call's ("host_no_answer", "busy", "off", "unavailable"), "ended" (the call ended
        meanwhile) or "not_found"."""
        call_uuid, by, user_id, notes = cmd["call_uuid"], cmd["by"], cmd["user_id"], cmd.get("notes", False)
        given = cmd["target"]
        target = Target(given["kind"], given["dial"], given["label"], given.get("number"))
        if self.meetings is not None and call_uuid in self.meetings.meetings:
            return await self.meetings.add(call_uuid, target, by=by, user_id=user_id)
        session = self.sessions.get(call_uuid)
        if session is None or self._stopping:
            return "not_found"
        if not cmd.get("host_extension"):
            return "no_extension"
        # The call's own task, which the call ending cancels: moving the caller into the room ends the call.
        task = session.start_meeting_task(cmd["host_extension"], by=by, user_id=user_id, notes=notes)
        await asyncio.wait({task})
        if task.cancelled():
            started = "started" if await session.became_meeting() else "ended"
        elif task.exception() is not None:
            log.error("Call %s: making it a meeting failed", call_uuid, exc_info=task.exception())
            return "failed"
        else:
            started = task.result()
        if started != "started":
            return started
        # The room is open. Keeva joins as the note-taker while the person is rung; if she can't, the meeting carries on
        # and the answer says so.
        taking = asyncio.create_task(self.meetings.notes_on(call_uuid, by=by), name="meeting-notes") if notes else None
        try:
            result = await self.meetings.add(call_uuid, target, by=by, user_id=user_id)
        finally:
            if taking is not None:
                await asyncio.wait({taking})
        if taking is None:
            return result
        if not taking.cancelled() and taking.exception() is None and taking.result() in ("started", "already"):
            return result
        return f"{result}:notes_failed"  # notes_on turned the notice off: joiners from now on hear none

    async def meeting_drop(self, cmd: dict) -> str:
        """Drop someone from the call's meeting, or Leave it (their own person): the registry's word, or "not_found"."""
        if self.meetings is None:
            return "not_found"
        return await self.meetings.drop(cmd["call_uuid"], cmd["person_id"], by=cmd["by"], user_id=cmd["user_id"])

    async def meeting_notes(self, cmd: dict) -> str:
        """Keeva takes notes (on) or stops: the registry's word. Without meetings here: "unavailable" or "not_found"."""
        if cmd["on"]:
            return await self.meetings.notes_on(cmd["call_uuid"], by=cmd["by"]) if self.meetings else "unavailable"
        return await self.meetings.notes_off(cmd["call_uuid"], by=cmd["by"]) if self.meetings else "not_found"

    async def meeting_end(self, cmd: dict) -> str:
        """End meeting: "ended", or "not_found"."""
        if self.meetings is None:
            return "not_found"
        return await self.meetings.end(cmd["call_uuid"], by=cmd["by"])

    async def call_ended(self, env: dict[str, str]) -> dict[str, str]:
        """The dialplan's question once AudioSocket() returns with the caller still on the line: did the AI end
        this call on purpose? Then it hangs up. Otherwise (we don't know the call because we crashed or
        restarted, or a fallback redirect failed) nothing is set and the dialplan rings the fallback."""
        self._prune()
        try:
            call_uuid = str(uuid.UUID(env.get("agi_arg_1", "")))
        except ValueError:
            return {}
        if self._hung_up.pop(call_uuid, None) is not None:
            return {"KEEVAH_END": "hangup"}
        log.warning("Call %s: audio ended without the AI hanging up; the dialplan sends the caller to the fallback",
                    call_uuid)
        return {}

    def _mark_hung_up(self, call_uuid: str) -> None:
        self._hung_up[call_uuid] = time.monotonic()

    async def handle_audiosocket(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            try:
                frame = await asyncio.wait_for(read_frame(reader), UUID_FRAME_TIMEOUT)
            except TimeoutError:
                frame = None
            if frame is None or frame[0] != KIND_UUID:
                log.warning("AudioSocket connection without a UUID frame; dropping")
                return
            try:
                call_uuid = parse_uuid(frame[1])
            except ValueError:
                log.warning("AudioSocket sent a malformed UUID; dropping")
                return
            ctx = self.pending.pop(call_uuid, None)
            self._registered_at.pop(call_uuid, None)
            if ctx is None:
                notes = self.meetings.notes.pop(call_uuid, None) if self.meetings is not None else None
                if notes is not None:
                    await notes.run(reader, writer)  # Keeva's own leg in a meeting's room
                    return
                said = self._notice_audio.pop(call_uuid, None)
                if said is not None:
                    await self._play_meeting_notice(said[0], writer, reader)
                    return
                if self._direct_audio.pop(call_uuid, None) is not None:
                    return  # a takeover's leg: nothing to say, so its audio ends and the dialplan bridges the caller
                consult = self._consult_audio.pop(call_uuid, (None, 0.0))[0]
                if consult is not None:
                    await self._run_consult(consult, reader, writer)
                    return
                log.warning("AudioSocket for unknown or expired call %s; dropping", call_uuid)
                return
            if isinstance(ctx.config.get("waiting_test"), dict):
                await self._play_waiting_test(ctx, reader, writer)
                return
            if "blocked_message" in ctx.config:
                await self._play_blocked_message(ctx, reader, writer)
                return
            recording = await self._notice_recording(ctx)
            bridge = self.bridge_factory({**ctx.config, "caller_number": ctx.caller_id, "caller_name": ctx.caller_name,
                                          "notice_played": recording is not None})
            session = CallSession(ctx, bridge, reader, writer, self.backend,
                                  self.transferer, self.summarizer, timing=self.timing.for_call(ctx.config),
                                  dead_letter_dir=self.dead_letter_dir,
                                  on_hang_up=lambda: self._mark_hung_up(call_uuid), notice=recording, consults=self,
                                  waiting=self.waiting, meetings=self.meetings)
            task = asyncio.current_task()
            self._active.add(task)
            self.sessions[call_uuid] = session
            try:
                await session.run()
            finally:
                self._active.discard(task)
                self.sessions.pop(call_uuid, None)
        except Exception:
            log.exception("AudioSocket handler crashed")
        finally:
            writer.close()

    async def _play_waiting_test(self, ctx: CallContext, reader: asyncio.StreamReader,
                                 writer: asyncio.StreamWriter) -> None:
        """A waiting audio test call: the person who answered hears what a caller waiting for `department` would
        (music, and a message when one is due), for the test's length, then it fades and the call hangs up."""
        test = ctx.config["waiting_test"]
        department = test.get("department") if isinstance(test.get("department"), str) else None
        seconds = test.get("seconds")
        seconds = float(seconds) if isinstance(seconds, (int, float)) and 1 <= seconds <= 300 else WAITING_TEST_SECONDS
        try:
            player = await asyncio.to_thread(self.waiting.player, ctx.config, department, call=ctx.call_uuid)
        except Exception:
            log.exception("Call %s: couldn't set up the waiting audio test; playing the hold tone", ctx.call_uuid)
            player = hold_tone_player()
        log.info("Call %s: playing the waiting audio (%s) as a test", ctx.call_uuid, player.name)
        task = asyncio.current_task()
        self._active.add(task)
        gone = asyncio.create_task(_until_hang_up(reader))
        loop = asyncio.get_running_loop()
        tick = self.timing.frame_interval
        playing = int(seconds / tick)
        next_tick = loop.time()
        try:
            for index in range(playing + FADE_FRAMES):
                if gone.done():
                    break
                next_tick += tick
                await asyncio.sleep(max(0.0, next_tick - loop.time()))
                frame = player.frame(index < playing)
                if frame is None:
                    continue
                writer.write(encode_frame(KIND_AUDIO, frame))
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            gone.cancel()
            self._active.discard(task)
        self._mark_hung_up(ctx.call_uuid)  # the dialplan hangs up, rather than ringing the fallback
        try:
            await self.backend.finish_test_call(ctx.tenant_id, ctx.call_uuid)
        except Exception:
            log.exception("Call %s: couldn't tell the backend the waiting audio test finished", ctx.call_uuid)

    async def _play_blocked_message(self, ctx: CallContext, reader: asyncio.StreamReader,
                                    writer: asyncio.StreamWriter) -> None:
        """A blocked caller (issue #35) hears the organisation's short recorded message, then the call hangs up. No
        AI, no call record (the backend logged the call when it blocked it). A missing recording just hangs up."""
        key = ctx.config.get("blocked_message")
        recording = None
        if key and self.notice_dir is not None:
            try:
                recording = await asyncio.to_thread(notice.load, key, self.notice_dir)
            except Exception:
                log.exception("Call %s: couldn't read the blocked-caller message", ctx.call_uuid)
        task = asyncio.current_task()
        self._active.add(task)
        gone = asyncio.create_task(_until_hang_up(reader))
        loop = asyncio.get_running_loop()
        tick = self.timing.frame_interval
        audio = bytes(recording or b"")
        next_tick = loop.time()
        try:
            for start in range(0, len(audio), FRAME_BYTES):
                if gone.done():
                    break
                next_tick += tick
                await asyncio.sleep(max(0.0, next_tick - loop.time()))
                writer.write(encode_frame(KIND_AUDIO, audio[start:start + FRAME_BYTES].ljust(FRAME_BYTES, b"\x00")))
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            gone.cancel()
            self._active.discard(task)
        self._mark_hung_up(ctx.call_uuid)  # the dialplan hangs up, rather than ringing the fallback

    async def _notice_recording(self, ctx: CallContext) -> bytes | None:
        """The AI notice's recording for this call, at 8 kHz. Read and converted in a worker thread the first time
        (tens of milliseconds), then kept, so other calls' audio never waits on it. None without a warning when the
        organisation has no notice key at all (it turned the notice off); a warning only when one was expected."""
        key = ctx.config.get("ai_notice_key")
        if not key:
            return None
        recording = None
        if self.notice_dir is not None:
            try:
                recording = await asyncio.to_thread(notice.load, key, self.notice_dir)
            except Exception:
                log.exception("Call %s: couldn't read the AI notice recording", ctx.call_uuid)
        if recording is None:
            log.warning("Call %s: the AI notice recording isn't available; the AI is told to say the notice itself",
                        ctx.call_uuid)
        return recording

    async def shutdown(self, servers: list[asyncio.Server], grace: float = SHUTDOWN_GRACE_SECONDS) -> None:
        """Stop taking calls, give live ones `grace` seconds to finish, then hand the rest to the
        fallback extension. Every call still gets its record written (or dead-lettered).

        FastAGI keeps answering (refusing new calls) until then: the dialplan asks it how each call ended,
        and without an answer it would ring the fallback for calls the AI finished normally."""
        self._stopping = True
        for server in servers:
            if server is not self._agi_server:
                server.close()
        active = set(self._active)
        if active:
            log.warning("Shutting down with %d call(s) in progress", len(active))
            _done, still_running = await asyncio.wait(active, timeout=grace)
            for task in still_running:
                task.cancel()
            if still_running:
                await asyncio.wait(still_running, timeout=SHUTDOWN_FINISH_SECONDS)
        if self.meetings is not None:
            # After the calls, whose moves into a meeting finish first. The rooms carry on in Asterisk, and their state
            # files are resumed at the next start.
            await self.meetings.stop()
        # A call can finish before Asterisk's question about it arrives; answer those first.
        loop = asyncio.get_running_loop()
        deadline = loop.time() + SHUTDOWN_ENDED_QUERY_SECONDS
        while self._hung_up and loop.time() < deadline:
            await asyncio.sleep(0.05)
        for server in servers:
            server.close()
        for server in servers:
            await server.wait_closed()

    async def start(self, fastagi_host: str, fastagi_port: int,
                    audiosocket_host: str, audiosocket_port: int, *, control_port: int | None = None,
                    control_secret: str = "") -> list[asyncio.Server]:
        agi = await serve_fastagi(fastagi_host, fastagi_port, self.register, call_ended=self.call_ended,
                                  consult=self.consult_started, consult_result=self.consult_result,
                                  meeting_notice=self.meeting_notice)
        audio = await asyncio.start_server(self.handle_audiosocket, audiosocket_host, audiosocket_port)
        self._agi_server = agi
        servers = [agi, audio]
        if self.meetings is not None:
            # Meetings that were going on when the service stopped carry on (or are recorded, if their room emptied
            # meanwhile): once calls are taken again, and before the dashboard's commands are.
            try:
                resumed = await self.meetings.resume()
            except Exception:
                log.exception("Couldn't look for meetings to carry on after the restart")
            else:
                if resumed:
                    log.info("Carrying on %d meeting(s) from before the restart", resumed)
        if control_port:
            # The dashboard's commands to calls in progress. Without it calls still work; only taking them doesn't.
            try:
                servers.append(await serve_control(control_port, control_secret, {
                    "put_through": lambda c: self.put_through(c["call_uuid"], c["extension"], c["by"], c["reason"]),
                    "meeting_add": self.meeting_add,
                    "meeting_drop": self.meeting_drop,
                    "meeting_end": self.meeting_end,
                    "meeting_notes": self.meeting_notes,
                }))
            except OSError:
                log.exception("Couldn't listen for the dashboard's call commands on port %s; staff can't take live "
                              "calls or hold meetings until this is fixed", control_port)
        return servers
