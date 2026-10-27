"""Transfers on the local Asterisk. See asterisk/extensions.conf.example.

1. start_consult(): a warm transfer. Synchronous AMI Originate of PJSIP/<ext>@<trunk> into [keevah-consult] while the
   caller stays on hold with the AI. Asterisk replies only once the colleague answers (or the ring times out); their
   leg then talks to the AI (telephony/consult.py), and the dialplan Bridge()s the caller in only on a yes.
2. cold_transfer(): a department set to Cold. AMI Redirect of the caller into [ai-transfer] with no time limit.
3. redirect(): blind AMI Redirect into [ai-transfer], used when the AI itself is unavailable or the caller presses 0.
"""
import asyncio
import logging
import re
from collections.abc import Callable
from contextlib import suppress

from backend.services.ami_service import AmiClient, AmiError

log = logging.getLogger(__name__)

FALLBACK_CONTEXT = "ai-transfer"
CONSULT_CONTEXT = "keevah-consult"
COLD_VARIABLE = "AI_TRANSFER_COLD"
# Values travel in an AMI "Variable: a=b,c=d" header, so commas and spaces are refused too.
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_./@:+\-]{1,128}$")
_EXTENSION = re.compile(r"^[0-9]{1,15}$")


class AsteriskTransferer:
    def __init__(self, ami_factory: Callable[[], AmiClient], *, ring_timeout: int = 25) -> None:
        self._ami = ami_factory
        self.ring_timeout = ring_timeout
        self._closing: set[asyncio.Task] = set()

    async def start_consult(self, caller_channel: str, trunk: str, extension: str, consult_id: str, label: str, *,
                            ring_timeout: int | None = None) -> bool:
        """Ring the department's extension into [keevah-consult] while the caller waits on hold. True = answered
        (their leg then reaches AGI /consult with KEEVAH_CONSULT_ID); False = no answer, or Asterisk refused the
        Originate (e.g. a dialplan without [keevah-consult]). `ring_timeout` is the organisation's ring time in
        seconds; without it, the service default."""
        ring = ring_timeout or self.ring_timeout
        if not _EXTENSION.match(extension) or not all(v and _SAFE_TOKEN.match(v)
                                                      for v in (caller_channel, trunk, consult_id)):
            log.error("Refusing to ring %r via %r for %r: unsafe or missing value", extension, trunk, caller_channel)
            return False
        label = "".join(c for c in label if c.isalnum() or c in " .'-+")[:40]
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
                Context=CONSULT_CONTEXT, Exten="s", Priority="1",
                Timeout=str(ring * 1000),
                CallerID=f'"AI: {label}"',
                Variable=f"KEEVAH_CONSULT_ID={consult_id},AI_CALLER_CHANNEL={caller_channel}",
            )
        except (AmiError, OSError, TimeoutError):
            log.info("Extension %s did not answer the warm transfer", extension)
            answered = False
        else:
            answered = True
        finally:
            self._close_later(ami)  # Logoff in the background: the caller is waiting on what happens next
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
