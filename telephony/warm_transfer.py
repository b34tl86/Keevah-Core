"""Warm (attended) transfer on the local Asterisk.

1. prepare_whisper(): speak "AI receptionist transferring John from Acme..." with Gemini and save it
   as an 8 kHz .sln file Asterisk can Playback().
2. redirect(): AMI Setvar AI_WHISPER on the caller channel, then AMI Redirect it to the
   `ai-transfer` dialplan context, which Dials the extension and plays the whisper to the
   agent (Dial U() subroutine) before bridging. See asterisk/extensions.conf.example.
"""
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

from backend.services.ami_service import AmiClient, AmiError
from telephony.audio import ASTERISK_RATE, GEMINI_OUTPUT_RATE, Resampler

log = logging.getLogger(__name__)

TRANSFER_CONTEXT = "ai-transfer"
WHISPER_MAX_AGE_SECONDS = 3600


class AsteriskTransferer:
    def __init__(self, ami_factory: Callable[[], AmiClient], synthesize: Callable[[str], Awaitable[bytes]],
                 sound_dir: Path, context: str = TRANSFER_CONTEXT) -> None:
        self._ami = ami_factory
        self._synthesize = synthesize
        self.sound_dir = Path(sound_dir)
        self.context = context

    async def prepare_whisper(self, call_uuid: str, text: str) -> str | None:
        name = str(uuid.UUID(call_uuid))  # never let anything else into a file name
        pcm_24k = await self._synthesize(text)
        pcm_8k = Resampler(GEMINI_OUTPUT_RATE, ASTERISK_RATE).convert(pcm_24k)
        if not pcm_8k:
            return None
        self.sound_dir.mkdir(parents=True, exist_ok=True)
        self._remove_stale()
        target = self.sound_dir / name
        target.with_suffix(".sln").write_bytes(pcm_8k)
        return str(target)  # Playback() takes the path without its extension

    async def redirect(self, channel: str, extension: str, whisper: str | None) -> bool:
        if not channel:
            log.error("Cannot transfer: Asterisk did not report the caller's channel")
            return False
        try:
            async with self._ami() as ami:
                await ami.action("Setvar", Channel=channel, Variable="AI_WHISPER", Value=whisper or "")
                await ami.action("Redirect", Channel=channel, Context=self.context, Exten=extension, Priority="1")
        except (AmiError, OSError, TimeoutError):
            log.exception("AMI redirect of %s to %s failed", channel, extension)
            return False
        log.info("Redirected %s to %s,%s", channel, self.context, extension)
        return True

    def _remove_stale(self) -> None:
        cutoff = time.time() - WHISPER_MAX_AGE_SECONDS
        for old in self.sound_dir.glob("*.sln"):
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass
