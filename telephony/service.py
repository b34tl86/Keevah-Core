"""Glues Asterisk's two connections for a call together.

1. Dialplan runs AGI(agi://.../session,<tenant_id>)  -> register(): fetch tenant config, mint CALL_UUID. A test
   call from Setup carries a one-off token (KEEVAH_TEST), claimed with the backend here; a refused claim (the
   route brought it to another organisation) is hung up.
2. Dialplan runs AudioSocket(${CALL_UUID},...)       -> handle_audiosocket(): look the call up, run it.
3. Dialplan runs AGI(agi://.../ended,${CALL_UUID})   -> call_ended(): did the AI end it on purpose? If not
   (we crashed, restarted, or a fallback redirect failed), the dialplan rings the fallback extension.
"""
import asyncio
import logging
import re
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from telephony.audiosocket import KIND_UUID, parse_uuid, read_frame
from telephony.call_session import CallContext, CallSession, Summarizer, Timing, Transferer
from telephony.fastagi import HANGUP, TEST_TOKEN_KEY, serve_fastagi

log = logging.getLogger(__name__)

PENDING_TTL_SECONDS = 60  # AudioSocket follows the AGI step within milliseconds
UUID_FRAME_TIMEOUT = 5.0
_TRUNK_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
SHUTDOWN_GRACE_SECONDS = 20.0   # let short calls finish naturally on restart
SHUTDOWN_FINISH_SECONDS = 30.0  # then: fallback transfer + summary + ingest per remaining call
SHUTDOWN_ENDED_QUERY_SECONDS = 2.0  # then: let the dialplan collect "the AI hung up" for calls just ended


class TelephonyService:
    def __init__(self, backend, bridge_factory: Callable[[dict], object], transferer: Transferer,
                 summarizer: Summarizer, *, timing: Timing = Timing(), dead_letter_dir: Path | None = None) -> None:
        self.backend = backend
        self.bridge_factory = bridge_factory
        self.transferer = transferer
        self.summarizer = summarizer
        self.timing = timing
        self.dead_letter_dir = dead_letter_dir
        self.pending: dict[str, CallContext] = {}
        self._registered_at: dict[str, float] = {}
        self._hung_up: dict[str, float] = {}  # calls the AI ended on purpose, until the dialplan asks
        self._active: set[asyncio.Task] = set()
        self._agi_server: asyncio.Server | None = None
        self._stopping = False

    async def register(self, env: dict[str, str]) -> dict[str, str]:
        if self._stopping:
            log.warning("Shutting down: new call left to the dialplan's fallback extension")
            return {}
        try:
            tenant_id = int(env.get("agi_arg_1", ""))
        except ValueError:
            log.error("AGI call without a numeric tenant id argument: %r", env.get("agi_arg_1"))
            return {}
        config = await self.backend.get_config(tenant_id)
        if config is None:
            return {}
        self._prune()
        call_uuid = str(uuid.uuid4())
        if token := env.get(TEST_TOKEN_KEY):
            claim = await self.backend.claim_test_call(token, tenant_id, call_uuid)
            if claim is None:
                log.warning("Call %s: couldn't claim its test-call token with the backend; going ahead as a normal "
                            "call", call_uuid)
            elif not claim.get("ok"):
                log.warning("Call %s: test call refused for tenant %s (%s); hanging up", call_uuid, tenant_id,
                            str(claim.get("reason") or "no reason given")[:200])
                return {HANGUP: "1"}
            else:
                log.info("Call %s is a test call for tenant %s", call_uuid, tenant_id)
        trunk = env.get("agi_arg_2", "")
        if trunk and not _TRUNK_NAME.match(trunk):
            log.error("Ignoring unsafe trunk name %r; warm transfers disabled for this call", trunk)
            trunk = ""
        self.pending[call_uuid] = CallContext(
            call_uuid=call_uuid, tenant_id=tenant_id, caller_id=env.get("agi_callerid", ""),
            channel=env.get("agi_channel", ""), config=config,
            started_at=datetime.now(timezone.utc).replace(tzinfo=None), trunk=trunk,
        )
        self._registered_at[call_uuid] = time.monotonic()
        log.info("Call %s registered for tenant %s from %s", call_uuid, tenant_id, env.get("agi_callerid"))
        variables = {"CALL_UUID": call_uuid}
        if config.get("ai_fallback_extension"):
            variables["FALLBACK_EXT"] = config["ai_fallback_extension"]
        return variables

    def _prune(self) -> None:
        cutoff = time.monotonic() - PENDING_TTL_SECONDS
        for call_uuid in [u for u, t in self._registered_at.items() if t < cutoff]:
            self.pending.pop(call_uuid, None)
            self._registered_at.pop(call_uuid, None)
        for call_uuid in [u for u, t in self._hung_up.items() if t < cutoff]:
            del self._hung_up[call_uuid]  # the caller had hung up too, so the dialplan never asked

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
                log.warning("AudioSocket for unknown or expired call %s; dropping", call_uuid)
                return
            bridge = self.bridge_factory({**ctx.config, "caller_number": ctx.caller_id})
            session = CallSession(ctx, bridge, reader, writer, self.backend,
                                  self.transferer, self.summarizer, timing=self.timing.for_call(ctx.config),
                                  dead_letter_dir=self.dead_letter_dir,
                                  on_hang_up=lambda: self._mark_hung_up(call_uuid))
            task = asyncio.current_task()
            self._active.add(task)
            try:
                await session.run()
            finally:
                self._active.discard(task)
        except Exception:
            log.exception("AudioSocket handler crashed")
        finally:
            writer.close()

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
                    audiosocket_host: str, audiosocket_port: int) -> list[asyncio.Server]:
        agi = await serve_fastagi(fastagi_host, fastagi_port, self.register, call_ended=self.call_ended)
        audio = await asyncio.start_server(self.handle_audiosocket, audiosocket_host, audiosocket_port)
        self._agi_server = agi
        return [agi, audio]
