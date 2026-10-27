"""Warm (attended) transfer on the local Asterisk, as in spec §6.4.

1. prepare_whisper(): speak "AI receptionist transferring John from Acme..." with Gemini and save it
   as an 8 kHz .sln file Asterisk can Playback().
2. connect_agent(): synchronous AMI Originate of PJSIP/<ext>@<trunk> into [ai-agent-leg] while the
   caller stays with the AI. Asterisk replies only once the agent answers (or the ring times out).
   On answer, [ai-agent-leg] plays the whisper to the agent and Bridge()s the waiting caller in,
   which closes the caller's AudioSocket. If nobody answers, the caller is still with the AI.
3. redirect(): blind AMI Redirect into [ai-transfer], used only when the AI itself is unavailable.
See asterisk/extensions.conf.example.
"""
import asyncio
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path

from backend.services.ami_service import AmiClient, AmiError
from telephony.audio import ASTERISK_RATE, GEMINI_OUTPUT_RATE, Resampler

log = logging.getLogger(__name__)

FALLBACK_CONTEXT = "ai-transfer"
AGENT_LEG_CONTEXT = "ai-agent-leg"
COLD_VARIABLE = "AI_TRANSFER_COLD"
WHISPER_MAX_AGE_SECONDS = 3600
# Values travel in an AMI "Variable: a=b,c=d" header, so commas and spaces are refused too.
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_./@:+\-]{1,128}$")
_EXTENSION = re.compile(r"^[0-9]{1,15}$")


class AsteriskTransferer:
    def __init__(self, ami_factory: Callable[[], AmiClient],
                 synthesize: Callable[[str, str | None, str | None], Awaitable[bytes]],  # (text, voice, model)
                 sound_dir: Path, *, ring_timeout: int = 25) -> None:
        self._ami = ami_factory
        self._synthesize = synthesize
        self.sound_dir = Path(sound_dir)
        self.ring_timeout = ring_timeout
        self._closing: set[asyncio.Task] = set()

    async def prepare_whisper(self, call_uuid: str, text: str, voice: str | None = None,
                              model: str | None = None) -> str | None:
        """`voice` is the organisation's receptionist voice, so the agent hears the same voice as the caller;
        `model` is the call's live model."""
        name = str(uuid.UUID(call_uuid))  # never let anything else into a file name
        pcm_24k = await self._synthesize(text, voice, model)
        pcm_8k = Resampler(GEMINI_OUTPUT_RATE, ASTERISK_RATE).convert(pcm_24k)
        if not pcm_8k:
            return None
        self.sound_dir.mkdir(parents=True, exist_ok=True)
        self._remove_stale()
        target = self.sound_dir / name
        target.with_suffix(".sln").write_bytes(pcm_8k)
        return str(target)  # Playback() takes the path without its extension

    async def connect_agent(self, caller_channel: str, trunk: str, extension: str, whisper: str | None,
                            caller_label: str, on_answered: Callable[[], None], *,
                            ring_timeout: int | None = None) -> bool:
        """`ring_timeout` is the organisation's ring time in seconds; without it, the service default."""
        ring = ring_timeout or self.ring_timeout
        values = [caller_channel, trunk] + ([whisper] if whisper else [])
        if not _EXTENSION.match(extension) or not all(v and _SAFE_TOKEN.match(v) for v in values):
            log.error("Refusing to ring %r via %r for %r: unsafe or missing value", extension, trunk, caller_channel)
            return False
        label = "".join(c for c in caller_label if c.isalnum() or c in " .'-+")[:40]
        ami = self._ami()
        try:
            await ami.__aenter__()
        except (AmiError, OSError, TimeoutError):
            log.exception("AMI unavailable; cannot ring %s", extension)
            return False
        try:
            await ami.action(
                "Originate",
                _timeout=ring + 10,
                Channel=f"PJSIP/{extension}@{trunk}",
                Context=AGENT_LEG_CONTEXT, Exten="s", Priority="1",
                Timeout=str(ring * 1000),
                CallerID=f'"AI: {label}"',
                Variable=f"AI_WHISPER={whisper or ''},AI_CALLER_CHANNEL={caller_channel}",
            )
        except (AmiError, OSError, TimeoutError):
            log.info("Extension %s did not answer the warm transfer", extension)
            answered = False
        else:
            on_answered()  # before any other await: Asterisk is about to pull the caller away
            answered = True
        finally:
            self._close_later(ami)
        return answered

    async def redirect(self, channel: str, extension: str) -> bool:
        if not channel or not _EXTENSION.match(extension):
            log.error("Cannot redirect %r to %r", channel, extension)
            return False
        try:
            async with self._ami() as ami:
                await ami.action("Redirect", Channel=channel, Context=FALLBACK_CONTEXT, Exten=extension, Priority="1")
        except (AmiError, OSError, TimeoutError):
            log.exception("AMI redirect of %s to %s failed", channel, extension)
            return False
        log.info("Redirected %s to %s,%s", channel, FALLBACK_CONTEXT, extension)
        return True

    async def cold_transfer(self, channel: str, extension: str) -> bool:
        """Put the caller straight through: mark the channel cold (AI_TRANSFER_COLD=1), then AMI Redirect into
        [ai-transfer], which then dials with no time limit so the PBX's own no-answer handling (ring group, queue,
        voicemail) applies. If the marker cannot be set the redirect still goes, and the caller gets the normal
        30-second dial. If the redirect fails the marker is cleared again (best effort), so a later press 0 or
        fallback redirect of the same channel keeps its time limit. True = Asterisk took the channel."""
        if not channel or not _SAFE_TOKEN.match(channel) or not _EXTENSION.match(extension):
            log.error("Cannot cold transfer %r to %r", channel, extension)
            return False
        try:
            async with self._ami() as ami:
                marked = False
                try:
                    await ami.action("Setvar", Channel=channel, Variable=COLD_VARIABLE, Value="1")
                    marked = True
                except (AmiError, OSError, TimeoutError):
                    log.warning("Could not mark %s as a cold transfer; it will ring for the normal time", channel)
                try:
                    await ami.action("Redirect", Channel=channel, Context=FALLBACK_CONTEXT, Exten=extension,
                                     Priority="1")
                except (AmiError, OSError, TimeoutError):
                    if marked:
                        with suppress(AmiError, OSError, TimeoutError):
                            await ami.action("Setvar", Channel=channel, Variable=COLD_VARIABLE, Value="")
                    raise
        except (AmiError, OSError, TimeoutError):
            log.exception("AMI cold transfer of %s to %s failed", channel, extension)
            return False
        log.info("Cold transferred %s to %s,%s", channel, FALLBACK_CONTEXT, extension)
        return True

    def _close_later(self, ami: AmiClient) -> None:
        task = asyncio.create_task(ami.__aexit__(None, None, None))
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    def _remove_stale(self) -> None:
        cutoff = time.time() - WHISPER_MAX_AGE_SECONDS
        for old in self.sound_dir.glob("*.sln"):
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass
