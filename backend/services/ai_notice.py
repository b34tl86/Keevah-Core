"""The AI notice every call opens with: "Hello, you're through to Sarah, the AI assistant at Acme. This call is transcribed."

On by default. Admins may reword it (Reception settings), but an empty wording means the default; Tenant.ai_notice_enabled
is the only switch that turns it off, and doing so is a compliance decision for the organisation, not a product
default - see the column's comment. It is recorded once per (wording, voice, model) in the organisation's voice, with
the speech path the voice samples use, and kept in AI_NOTICE_DIR as 24 kHz 16-bit mono PCM named by its key. The
telephony service plays it as each call's first audio (telephony/notice.py); a call whose recording is missing has
the AI say it instead.

Recorded in the background whenever the wording, receptionist name, organisation name, voice or live model changes,
and for every active organisation at start-up, then hourly (which also retries a recording that failed).
"""
import asyncio
import hashlib
import json
import logging
import os
import re
import tempfile
import time
import weakref
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import Tenant
from backend.services import ai_models, gemini_key
from backend.services.wording import possessive

log = logging.getLogger(__name__)

DEFAULT = "Hello, you're through to {receptionist_name}, the AI assistant at {organisation}. This call is transcribed."
DEFAULT_NO_NAME = "Hello, you're through to the AI assistant at {organisation}. This call is transcribed."
DEFAULT_VOICE = "Aoede"  # as the telephony service: an organisation without a voice speaks in this one
MEETING_NOTICE = "Keeva, an AI assistant, is taking notes on this call."
MAX_LENGTH = 240
LONGEST_NAME = 40  # RECEPTIONIST_NAME_MAX: a wording's {receptionist_name} is measured at this length
SYNTH_TIMEOUT = 20.0
RECORDING_VERSION = "v1"  # part of every key: bump it when the recording changes, so old files are never played
RERECORD_EVERY = timedelta(hours=1)
UNUSED_KEPT_FOR = 24 * 3600  # seconds a recording no organisation uses (an earlier wording) is kept
PART_KEPT_FOR = 3600  # seconds a half-written file left by a crash is kept

ONE_LINE = "The notice must fit on one line."
TOO_LONG = "The notice can be up to 240 characters."
PLACEHOLDERS = "Only {receptionist_name} and {organisation} can be filled in."
SAYS_AI = "The notice must say the caller is speaking with an AI."
SAYS_TRANSCRIBED = "The notice must say the call is transcribed or recorded."

_PLACEHOLDER = re.compile(r"\{(receptionist_name|organisation)\}")
# Everything fill() replaces, found in one pass so a name containing a placeholder is never expanded again. A saved
# wording's "{organisation}'s" or "{receptionist_name}'s" (either case of the s, and the straight, curly or a
# lookalike apostrophe: ' \u2019 \u2018 \u02bc \u00b4 `) takes the possessive house rule.
_FILL = re.compile(
    r"\{(organisation|receptionist_name)\}['\u2019\u2018\u02bc\u00b4`][sS]\b|\{receptionist_name\}|\{organisation\}")
_LINE_BREAK = re.compile(r"[\n\r\v\f\x1c\x1d\x1e\x85  ]")  # everything str.splitlines() splits on
_AI = re.compile(r"\bAI\b")
_TRANSCRIBED = re.compile(r"transcri|record", re.IGNORECASE)
# "record", "recorded" or "recording" as a word, or "unrecorded"; a word before it is checked for a negation.
_RECORDED = re.compile(r"\b(un)?record(?:ed|ing)?\b", re.IGNORECASE)
_WORD = re.compile(r"[\w'\u2019\u2018\u02bc]+")
_NEGATION = re.compile(r"(not|never|no|n['\u2019\u2018\u02bc]t)", re.IGNORECASE)
NEGATION_WORDS = 3  # how far back a negation reaches: "won't ever be recorded"
_KEY = re.compile(r"[0-9a-f]{64}")
_RECORDING = re.compile(r"[0-9a-f]{64}\.pcm")
# One lock per key while it is in use (a lock nobody holds goes away), so a wording is recorded once at a time.
_locks: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


@dataclass(frozen=True)
class Notice:
    text: str
    voice: str
    model: str

    @property
    def key(self) -> str:
        return key(self.text, self.voice, self.model)


# ------------------------------------------------------------------ wording


def normalise(template: str | None) -> str | None:
    """What a saved wording means: None (the default) for nothing, or nothing but spaces."""
    text = (template or "").strip()
    return text or None


def _name(tenant) -> str | None:
    return " ".join((tenant.receptionist_name or "").split()) or None


def fill(template: str, organisation: str, receptionist_name: str | None) -> str:
    """The two placeholders filled in as plain text. Never str.format: a wording's other braces could reach into
    objects, and a name's braces or backslashes are words, not more placeholders. Always one line."""
    values = {"organisation": organisation or "", "receptionist_name": receptionist_name or ""}

    def replace(match: re.Match) -> str:
        token = match.group(0)
        if token in ("{receptionist_name}", "{organisation}"):
            return values[token[1:-1]]
        return possessive(values[match.group(1)])

    return " ".join(_FILL.sub(replace, template).split())


def says_recorded(text: str) -> bool:
    """The wording says the call is recorded, for call recording (#32): "record", "recorded" or "recording" with no
    negation in the few words before it ("not", "never", "no", any "n't" with a straight or curly apostrophe), and
    not "unrecorded". Any case, any spacing. A wording that only says it negated never counts."""
    text = text or ""
    for match in _RECORDED.finditer(text):
        if match.group(1):
            continue  # "unrecorded"
        before = _WORD.findall(text[:match.start()])[-NEGATION_WORDS:]
        if not any(_NEGATION.fullmatch(word) or _NEGATION.fullmatch(word[-3:]) for word in before):
            return True
    return False


def validate(template: str, tenant) -> str | None:
    """Why this wording can't be saved for `tenant`, in plain words; None when it can.

    What it must say is judged on the wording's own words, so an organisation called "AI Labs" or "Record Shop"
    doesn't say it for them. The length is of the text as spoken with the organisation's current name, with a
    receptionist name counted at the longest allowed, so setting a name later can't push it over."""
    text = template.strip()
    if _LINE_BREAK.search(text):
        return ONE_LINE
    words = _PLACEHOLDER.sub(" ", text)
    if "{" in words or "}" in words:
        return PLACEHOLDERS
    if not _AI.search(words):
        return SAYS_AI
    if not _TRANSCRIBED.search(words):
        return SAYS_TRANSCRIBED
    if len(fill(text, tenant.name, "x" * LONGEST_NAME)) > MAX_LENGTH:
        return TOO_LONG
    return None


def wording(template: str | None, tenant) -> str:
    """The notice `tenant`'s callers hear with this wording: the default when it is empty, or when it can't be used
    as it stands (e.g. the organisation was renamed and it no longer fits); the default without a name when it
    needs a receptionist name and none is set."""
    return fill(effective_template(template, tenant), tenant.name, _name(tenant))


def effective_template(template: str | None, tenant) -> str:
    """The wording `wording()` fills in, placeholders and all, after its fallbacks to the default."""
    template = normalise(template)
    if template is not None and validate(template, tenant) is not None:
        template = None
    template = template or DEFAULT
    if _name(tenant) is None and "{receptionist_name}" in template:
        template = DEFAULT_NO_NAME
    return template


def render(tenant) -> str:
    return wording(tenant.ai_notice_template, tenant)


def tells_recorded(tenant) -> bool:
    """Callers of `tenant` are told the call is recorded (#32): the notice is on, and the wording they hear says so in
    its own words. Judged with the names left out (as validate() judges), so an organisation called "Record Shop"
    or a receptionist called "Recording Rita" never says it for the notice."""
    if not tenant.ai_notice_enabled:
        return False
    return says_recorded(_PLACEHOLDER.sub(" ", effective_template(tenant.ai_notice_template, tenant)))


def for_tenant(tenant, live_model: str) -> Notice:
    """The notice `tenant`'s calls open with, in its voice, from this live model."""
    return draft(tenant, tenant.ai_notice_template, live_model)


def draft(tenant, template: str | None, live_model: str) -> Notice:
    """The notice as it would be with this wording (Listen, before saving)."""
    return Notice(wording(template, tenant), tenant.ai_voice or DEFAULT_VOICE, live_model)


# ------------------------------------------------------------------ the recording


def key(text: str, voice: str, model: str) -> str:
    raw = json.dumps([RECORDING_VERSION, text, voice, model], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def meeting_notice_text() -> str:
    """What every leg joining a meeting with notes hears first (#57). Fixed: it is never reworded."""
    return MEETING_NOTICE


def meeting_notice_key(voice: str, model: str) -> str:
    return key(MEETING_NOTICE, voice, model)


def path(key: str) -> Path:
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise ValueError("Not an AI notice key")
    return Path(settings.ai_notice_dir) / f"{key}.pcm"


def audio_ready(key: str) -> bool:
    return path(key).is_file()


async def _synthesize(text: str, voice: str, model: str) -> bytes:
    """24 kHz PCM spoken by Gemini: the path the voice samples and the transfer announcements use."""
    from telephony.gemini_audio_bridge import gemini_connector, synthesize_announcement

    return await synthesize_announcement(gemini_connector(gemini_key.current()), model, text,
                                         timeout=SYNTH_TIMEOUT, voice=voice)


def _write_whole(target: Path, data: bytes) -> None:
    """Write beside the target, then swap it in: the telephony service never reads half a file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, part = tempfile.mkstemp(dir=target.parent, prefix=f".{target.stem[:12]}-", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(part, 0o644)  # not secret; readable by a telephony service running as another user
        os.replace(part, target)
    except BaseException:
        with suppress(OSError):
            os.unlink(part)
        raise


async def _speak(text: str, voice: str, model: str) -> bytes | None:
    """Gemini's 24 kHz PCM for `text`; None (logged, the provider's message left out) when it can't."""
    try:
        pcm = await _synthesize(text, voice, model)
    except Exception as exc:  # noqa: BLE001 - busy, retired model, network: the provider's message stays out
        log.warning("AI notice recording failed (%s); calls fall back to the AI saying it", type(exc).__name__)
        return None
    pcm = pcm[:len(pcm) - len(pcm) % 2]
    if not pcm:
        log.warning("AI notice recording came back empty; calls fall back to the AI saying it")
        return None
    return pcm


async def ensure_audio(text: str, voice: str, model: str) -> Path | None:
    """The recording of `text`, made now if there isn't one. None when Gemini or the disk failed: nothing is
    saved then, so the next attempt tries again."""
    notice_key = key(text, voice, model)
    target = path(notice_key)
    lock = _locks.get(notice_key)
    if lock is None:
        lock = _locks[notice_key] = asyncio.Lock()
    async with lock:
        if target.is_file():
            return target
        pcm = await _speak(text, voice, model)
        if pcm is None:
            return None
        try:
            await asyncio.to_thread(_write_whole, target, pcm)
        except OSError as exc:
            log.warning("Couldn't save the AI notice recording in %s (%s)", target.parent, exc.strerror or exc)
            return None
        log.info("AI notice recorded (%s, %s)", voice, model)
        return target


async def listen(notice: Notice, *, keep: bool) -> bytes | None:
    """The notice's audio (24 kHz PCM) for Listen. Kept in the shared folder only when `keep` (it is what calls can
    play: the saved wording or the default); any other draft is spoken and not saved, unless already recorded."""
    target: Path | None = path(notice.key)
    if keep:
        target = await ensure_audio(notice.text, notice.voice, notice.model)
    elif not target.is_file():
        return await _speak(notice.text, notice.voice, notice.model)
    if target is None:
        return None
    try:
        return target.read_bytes() or None
    except OSError:
        log.warning("Couldn't read the AI notice recording back to play it")
        return None


def problem(tenant) -> str | None:
    """Why the organisation's saved wording isn't what callers hear (they hear the default), in the words saving it
    would have used; None when there is no saved wording, or it is in use."""
    template = normalise(tenant.ai_notice_template)
    return validate(template, tenant) if template is not None else None


async def ensure_all(notices: Iterable[Notice]) -> None:
    """Record each notice that isn't recorded yet, one at a time (they share Gemini's quota)."""
    seen: set[str] = set()
    for notice in notices:
        if notice.key not in seen:
            seen.add(notice.key)
            await ensure_audio(notice.text, notice.voice, notice.model)


def active_notices(db: Session) -> list[tuple[Tenant, Notice]]:
    """Every active organisation with the notice enabled, with the notice its calls use now."""
    model = ai_models.get_models(db).live_model
    tenants = db.scalars(
        select(Tenant).where(Tenant.is_active.is_(True), Tenant.ai_notice_enabled.is_(True))
        .order_by(Tenant.name, Tenant.id))
    return [(tenant, for_tenant(tenant, model)) for tenant in tenants]


def wanted(db: Session) -> list[Notice]:
    """Every recording calls can play now: each active organisation's notice (when it's on) and its typed waiting
    messages (backend/services/waiting_audio.py), which are recorded, and kept, the same way. One read of the
    organisations."""
    from backend.services import waiting_audio

    model = ai_models.get_models(db).live_model
    tenants = db.scalars(select(Tenant).where(Tenant.is_active.is_(True)).order_by(Tenant.name, Tenant.id)).all()
    notices = [for_tenant(tenant, model) for tenant in tenants if tenant.ai_notice_enabled]
    notices += [notice for tenant in tenants for notice in waiting_audio.spoken(tenant, model)]
    notices += [Notice(MEETING_NOTICE, tenant.ai_voice or DEFAULT_VOICE, model)
                for tenant in tenants if tenant.meetings_enabled]  # what a meeting's joiners hear (#57)
    from backend.services import call_blocking  # what blocked callers hear, when they get a message (issue #35)

    return notices + [n for tenant in tenants if (n := call_blocking.message_notice(tenant, model)) is not None]


def _tidy(keep: set[str], now: float) -> None:
    """Remove recordings no organisation uses (earlier wordings) after a day, and files a crash left
    half-written after an hour. Anything else in the folder is left alone."""
    folder = Path(settings.ai_notice_dir)
    if not folder.is_dir():
        return
    for entry in folder.iterdir():
        name = entry.name
        if _RECORDING.fullmatch(name):
            if name[:-4] in keep:
                continue
            kept_for = UNUSED_KEPT_FOR
        elif name.startswith(".") and name.endswith(".part"):
            kept_for = PART_KEPT_FOR
        else:
            continue
        with suppress(OSError):
            if entry.is_file() and now - entry.stat().st_mtime > kept_for:
                entry.unlink()


async def record_all(session_factory: Callable[[], Session]) -> None:
    def current() -> list[Notice]:
        with session_factory() as db:
            return wanted(db)

    await ensure_all(await asyncio.to_thread(current))
    # What is in use is read again just before tidying: a wording put back while the recordings were being made
    # keeps its recording, however old.
    in_use = {notice.key for notice in await asyncio.to_thread(current)}
    await asyncio.to_thread(_tidy, in_use, time.time())


def jobs(session_factory: Callable[[], Session]) -> list:
    """Records every active organisation's notice at start-up, then each hour retries any that are missing."""
    from backend.services.scheduler import Job

    async def record_missing() -> None:
        from backend.services import asterisk_config

        await record_all(session_factory)
        # Typed waiting messages just recorded go into the waiting audio Asterisk plays on transfers (issue #30).
        await asyncio.to_thread(asterisk_config.sync_with, session_factory)

    return [Job("ai_notice", record_missing, every=RERECORD_EVERY)]
