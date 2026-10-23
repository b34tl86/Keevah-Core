"""Glues Asterisk's two connections for a call together.

1. Dialplan runs AGI(agi://.../session,<tenant_id>)  -> register(): fetch tenant config, mint CALL_UUID.
2. Dialplan runs AudioSocket(${CALL_UUID},...)       -> handle_audiosocket(): look the call up, run it.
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
from telephony.fastagi import serve_fastagi

log = logging.getLogger(__name__)

PENDING_TTL_SECONDS = 60  # AudioSocket follows the AGI step within milliseconds
UUID_FRAME_TIMEOUT = 5.0
_TRUNK_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")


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

    async def register(self, env: dict[str, str]) -> dict[str, str]:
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
            session = CallSession(ctx, self.bridge_factory(ctx.config), reader, writer, self.backend,
                                  self.transferer, self.summarizer, timing=self.timing,
                                  dead_letter_dir=self.dead_letter_dir)
            await session.run()
        except Exception:
            log.exception("AudioSocket handler crashed")
        finally:
            writer.close()

    async def start(self, fastagi_host: str, fastagi_port: int,
                    audiosocket_host: str, audiosocket_port: int) -> list[asyncio.Server]:
        agi = await serve_fastagi(fastagi_host, fastagi_port, self.register)
        audio = await asyncio.start_server(self.handle_audiosocket, audiosocket_host, audiosocket_port)
        return [agi, audio]
