"""Transfers on the local Asterisk. See asterisk/extensions.conf.example.

1. start_consult(): a warm transfer. Synchronous AMI Originate of PJSIP/<ext>@<trunk> into [keevah-consult] while the
   caller stays on hold with the AI. Asterisk replies only once the colleague answers (or the ring times out); their
   leg then talks to the AI (telephony/consult.py), and the dialplan Bridge()s the caller in only on a yes. The leg is
   originated with its own ChannelId, so if the caller hangs up or presses 0 while it rings, it is hung up too.
2. cold_transfer(): a department set to Cold. AMI Redirect of the caller into [ai-transfer] with no time limit.
3. redirect(): blind AMI Redirect into [ai-transfer], used when the AI itself is unavailable or the caller presses 0.
"""
import asyncio
import logging
import re
import uuid
from collections.abc import Callable
from contextlib import suppress

from backend.services.ami_service import AmiClient, AmiError

log = logging.getLogger(__name__)

FALLBACK_CONTEXT = "ai-transfer"
CONSULT_CONTEXT = "keevah-consult"
COLD_VARIABLE = "AI_TRANSFER_COLD"
# On the caller's channel: the music on hold class [ai-transfer]'s Dial() plays while the extension rings (the waiting
# audio set for the department or organisation, telephony/waiting.py transfer_class); empty: ringing.
MOH_VARIABLE = "AI_MOH_CLASS"
_MOH = re.compile(r"^(?:keevah-[a-z0-9-]{1,72})?$")
# On the caller's channel: the dialplan after AudioSocket() hangs up instead of ringing the fallback (see
# end_after_bridge). The same variable /ended sets for calls the AI ended on purpose.
END_VARIABLE = "KEEVAH_END"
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
        Originate. A dialplan without [keevah-consult] usually still rings and answers (True), then drops the leg or
        sends it to the default context, so it never reaches /consult (CallSession counts that as no answer and logs
        the likely cause). `ring_timeout` is the organisation's ring time in seconds; without it, the service
        default."""
        ring = ring_timeout or self.ring_timeout
        if not _EXTENSION.match(extension) or not all(v and _SAFE_TOKEN.match(v)
                                                      for v in (caller_channel, trunk, consult_id)):
            log.error("Refusing to ring %r via %r for %r: unsafe or missing value", extension, trunk, caller_channel)
            return False
        label = "".join(c for c in label if c.isalnum() or c in " .'-+")[:40]
        channel_id = str(uuid.uuid4())  # the colleague's leg, by an id we know: see the CancelledError below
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
                ChannelId=channel_id,
            )
        except (AmiError, OSError, TimeoutError) as exc:
            # Asterisk's own words say whether it was no answer, busy, declined or a refusal (a wrong trunk or
            # extension): they are what tells those apart when a warm transfer ends at once.
            log.warning("Extension %s did not answer the warm transfer: %s", extension, str(exc)[:200] or type(exc).__name__)
            answered = False
        except asyncio.CancelledError:
            # The caller hung up or pressed 0 while the colleague's phone rings. Asterisk rings on regardless (and an
            # answer would find the consult gone), so hang the leg up, in the background: the call is ending now.
            self._in_background(self._hang_up(channel_id, extension))
            raise
        else:
            answered = True
        finally:
            self._close_later(ami)  # Logoff in the background: the caller is waiting on what happens next
        return answered

    async def _hang_up(self, channel_id: str, extension: str) -> None:
        """Best effort: AMI Hangup of a leg we originated. A failure is logged; an answer then finds no consult and
        is hung up by the dialplan anyway."""
        try:
            async with self._ami() as ami:
                await ami.action("Hangup", Channel=channel_id)
        except (AmiError, OSError, TimeoutError):
            log.warning("Couldn't stop extension %s ringing after the warm transfer was given up", extension)
        else:
            log.info("Stopped extension %s ringing: the warm transfer was given up", extension)

    async def _set_moh(self, ami: AmiClient, channel: str, moh: str | None) -> None:
        """Best effort: what the caller hears while [ai-transfer] rings (MOH_VARIABLE). None: left as the dialplan set
        it. A failure is logged; the caller then hears the organisation's waiting audio (the route sets it)."""
        if moh is None:
            return
        if not _MOH.fullmatch(moh):
            log.error("Not setting the waiting audio class %r on %s: not a Keevah class", moh, channel)
            return
        try:
            await ami.action("Setvar", Channel=channel, Variable=MOH_VARIABLE, Value=moh)
        except (AmiError, OSError, TimeoutError):
            log.warning("Could not set the waiting audio for %s's transfer; it plays the organisation's", channel)

    async def redirect(self, channel: str, extension: str, *, moh: str | None = None) -> bool:
        """Blind AMI Redirect into [ai-transfer] (the fallback, press 0), with `moh` as the waiting audio class."""
        if not channel or not _EXTENSION.match(extension):
            log.error("Cannot redirect %r to %r", channel, extension)
            return False
        try:
            async with self._ami() as ami:
                await self._set_moh(ami, channel, moh)
                await ami.action("Redirect", Channel=channel, Context=FALLBACK_CONTEXT, Exten=extension, Priority="1")
        except (AmiError, OSError, TimeoutError):
            log.exception("AMI redirect of %s to %s failed", channel, extension)
            return False
        log.info("Redirected %s to %s,%s", channel, FALLBACK_CONTEXT, extension)
        return True

    async def cold_transfer(self, channel: str, extension: str, *, moh: str | None = None) -> bool:
        """Put the caller straight through: mark the channel cold (AI_TRANSFER_COLD=1), then AMI Redirect into
        [ai-transfer], which then dials with no time limit so the PBX's own no-answer handling (ring group, queue,
        voicemail) applies. If the marker cannot be set the redirect still goes, and the caller gets the normal
        30-second dial. If the redirect fails the marker is cleared again (best effort), so a later press 0 or
        fallback redirect of the same channel keeps its time limit. `moh`: the waiting audio class the caller hears
        while it rings (RING, "", for ringing; None leaves the dialplan's). True = Asterisk took the channel."""
        if not channel or not _SAFE_TOKEN.match(channel) or not _EXTENSION.match(extension):
            log.error("Cannot cold transfer %r to %r", channel, extension)
            return False
        try:
            async with self._ami() as ami:
                await self._set_moh(ami, channel, moh)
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

    async def end_after_bridge(self, channel: str) -> bool:
        """A warm transfer is about to Bridge() the caller to the colleague. When the colleague hangs up first, Asterisk
        doesn't hang the caller up: it puts them back in their dialplan, after the AI's AudioSocket(), which would ring
        the fallback extension. KEEVAH_END=hangup on the caller's own channel makes it hang up there instead, however
        long the conversation, and whatever happens to this service meanwhile. True = set."""
        if not channel or not _SAFE_TOKEN.match(channel):
            log.error("Cannot mark %r to hang up after its transfer", channel)
            return False
        try:
            async with self._ami() as ami:
                await ami.action("Setvar", Channel=channel, Variable=END_VARIABLE, Value="hangup")
        except (AmiError, OSError, TimeoutError):
            log.exception("Could not mark %s to hang up after its transfer; if the colleague hangs up first, the "
                          "caller will hear the fallback extension ring", channel)
            return False
        return True

    def _close_later(self, ami: AmiClient) -> None:
        self._in_background(ami.__aexit__(None, None, None))

    def _in_background(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)
