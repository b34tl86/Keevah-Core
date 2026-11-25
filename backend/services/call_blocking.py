"""Spam and robocall blocking (issue #35): who is blocked, what a blocked caller gets, and calls that look like spam.

Every call is screened before the AI answers (POST /internal/calls/screen, from the telephony service's AGI step):
a number on the organisation's blocklist, or on the platform's (kept by super admins), is turned away as the
organisation chose (hang up, a short recorded message, or the fallback extension) and logged as a blocked call,
which is never counted as AI usage. Staff extensions, contacts an admin added or staff dialled (not callers saved From
a call, issue #41) and the organisation's allow list are
never blocked, whatever the lists say.

Numbers are compared as `number_key` makes them: digits only, whatever the phone system wrapped them in. An
international number loses its 00 or +; a local one keeps its leading 0 ("050 123 4567" -> "0501234567"), and
matches the same number in international form ("+971 50 123 4567") by its digits after the 0. Prefixes match the
start of the number as it arrived, so "+234" catches "+234…" and "00234…".

After a call, `assess_spam` flags it as likely spam when the caller said nothing, or the same number keeps making
very short calls, or rings many times in a short time; with auto-block on, the last two add the number to the
blocklist.

Other features use `is_blocked(db, tenant_id, number)` to leave blocked numbers out (e.g. saving callers as contacts).
"""
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import CallBlockEntry, CallLog, Contact, Disposition, Tenant
from backend.models.contact import SOURCE_ADMIN, SOURCE_DIAL_OUT
from backend.services import ai_notice, call_facts, call_tally
from backend.services.errors import field_error
from telephony.staff_calls import AMBIGUOUS, RECOGNISED, caller_digits, match_call

log = logging.getLogger(__name__)

BLOCK, ALLOW = "block", "allow"
NUMBER, PREFIX = "number", "prefix"
HANG_UP, MESSAGE, FALLBACK = "hang_up", "message", "fallback"
ACTIONS = (HANG_UP, MESSAGE, FALLBACK)
SOURCES = ("manual", "call", "auto")
MAX_ENTRIES = 2000  # per list owner: an organisation, or the platform
LABEL_MAX = 40
NOTE_MAX = 200
MIN_NUMBER_DIGITS, MAX_NUMBER_DIGITS = 3, 15
MIN_PREFIX_DIGITS, MAX_PREFIX_DIGITS = 2, 12
MIN_SUFFIX_DIGITS = 6  # a local number matches an international one by at least this many digits after its 0

MESSAGE_MAX = 160
DEFAULT_MESSAGE = "Sorry, {organisation} can't take your call. Goodbye."

# Likely spam, judged on each call when it is saved.
NO_SPEECH = "no_speech"  # the caller said nothing at all on a call of NO_SPEECH_SECONDS or more
SHORT_REPEAT = "short_repeat"  # SHORT_REPEAT_CALLS calls under SHORT_SECONDS from one number within a day
MANY_CALLS = "many_calls"  # MANY_CALLS_COUNT calls from one number within an hour
SPAM_REASONS = (NO_SPEECH, SHORT_REPEAT, MANY_CALLS)
AUTO_BLOCK_REASONS = (SHORT_REPEAT, MANY_CALLS)  # one silent call is not enough to block anyone
NO_SPEECH_SECONDS = 10
SHORT_SECONDS = 15
SHORT_REPEAT_CALLS, SHORT_REPEAT_WINDOW = 3, timedelta(hours=24)
MANY_CALLS_COUNT, MANY_CALLS_WINDOW = 5, timedelta(hours=1)
REASON_WORDS = {NO_SPEECH: "the caller said nothing", SHORT_REPEAT: "very short repeat calls",
                MANY_CALLS: "many calls in a short time"}

_TYPED = re.compile(r"\+?[\d\s\-().]+")
BAD_NUMBER = "Enter a phone number using digits, spaces, + and - only."
TOO_SHORT_NUMBER = f"A number needs {MIN_NUMBER_DIGITS} to {MAX_NUMBER_DIGITS} digits."
TOO_SHORT_PREFIX = f"A prefix needs {MIN_PREFIX_DIGITS} to {MAX_PREFIX_DIGITS} digits."
TOO_MANY = f"Up to {MAX_ENTRIES:,} numbers on each list."
NO_NUMBER = "This call didn't show the caller's number, so it can't be blocked."
MESSAGE_ONE_LINE = "The message must fit on one line."
MESSAGE_TOO_LONG = f"The message can be up to {MESSAGE_MAX} characters."
MESSAGE_PLACEHOLDERS = "Only {organisation} can be filled in."


# ------------------------------------------------------------------ numbers


def number_key(raw: str | None) -> str:
    """A caller ID or a typed number as it is compared: digits only; 00 dropped from an international number."""
    digits = caller_digits(raw)
    return digits[2:] if digits.startswith("00") else digits


def _national(key: str) -> str | None:
    """The digits after a local number's leading 0; None when it isn't written as a local number."""
    return key[1:] if key.startswith("0") and not key.startswith("00") else None


def same_number(a: str, b: str) -> bool:
    """Two number keys name the same phone: equal, or one local ("0501234567") and the other the same number with a
    country code of 1-3 digits in front ("971501234567")."""
    if not a or not b:
        return False
    if a == b:
        return True
    for local, international in ((a, b), (b, a)):
        rest = _national(local)
        if (rest and len(rest) >= MIN_SUFFIX_DIGITS and not international.startswith("0")
                and international.endswith(rest) and 1 <= len(international) - len(rest) <= 3):
            return True
    return False


def entry_matches(entry: CallBlockEntry, key: str) -> bool:
    if not key:
        return False
    return key.startswith(entry.value) if entry.kind == PREFIX else same_number(entry.value, key)


def tidy_label(text: str) -> str:
    return " ".join((text or "").split())[:LABEL_MAX]


def parse_entry(text: str, kind: str) -> tuple[str, str]:
    """(key, label) for a typed number or prefix, or a 422 under "number"."""
    label = tidy_label(text)
    if not label or not _TYPED.fullmatch(label):
        raise field_error("number", BAD_NUMBER, 422)
    key = number_key(label)
    low, high, problem = ((MIN_PREFIX_DIGITS, MAX_PREFIX_DIGITS, TOO_SHORT_PREFIX) if kind == PREFIX
                          else (MIN_NUMBER_DIGITS, MAX_NUMBER_DIGITS, TOO_SHORT_NUMBER))
    if not low <= len(key) <= high:
        raise field_error("number", problem, 422)
    return key, label


# ------------------------------------------------------------------ what a blocked caller gets


@dataclass(frozen=True)
class BlockSettings:
    action: str = HANG_UP
    message: str | None = None  # the wording; None: DEFAULT_MESSAGE
    auto_block: bool = False

    def stored(self) -> dict:
        return {"action": self.action, "message": self.message, "auto_block": self.auto_block}


def settings_of(tenant: Tenant) -> BlockSettings:
    raw = tenant.call_blocking if isinstance(tenant.call_blocking, dict) else {}
    action = raw.get("action") if raw.get("action") in ACTIONS else HANG_UP
    message = raw.get("message") if isinstance(raw.get("message"), str) and raw.get("message").strip() else None
    return BlockSettings(action, message, raw.get("auto_block") is True)


def message_problem(template: str) -> str | None:
    text = template.strip()
    if any(ch in text for ch in "\n\r\v\f\x85  "):
        return MESSAGE_ONE_LINE
    if "{" in text.replace("{organisation}", "") or "}" in text.replace("{organisation}", ""):
        return MESSAGE_PLACEHOLDERS
    if len(text) > MESSAGE_MAX:
        return MESSAGE_TOO_LONG
    return None


def message_text(tenant: Tenant, template: str | None = None) -> str:
    """What a blocked caller hears with the "message" action: the organisation's wording, or the default."""
    template = (template if template is not None else settings_of(tenant).message) or DEFAULT_MESSAGE
    if message_problem(template):
        template = DEFAULT_MESSAGE
    return ai_notice.fill(template, tenant.name, tenant.receptionist_name)


def message_notice(tenant: Tenant, live_model: str) -> ai_notice.Notice | None:
    """The recording a blocked caller hears, made and kept like the AI notice; None unless the action is "message"."""
    if settings_of(tenant).action != MESSAGE:
        return None
    return ai_notice.Notice(message_text(tenant), tenant.ai_voice or ai_notice.DEFAULT_VOICE, live_model)


# ------------------------------------------------------------------ who is never blocked


def exempt_reason(db: Session, tenant: Tenant | None, key: str) -> str | None:
    """Why a number is never blocked here: "staff" (a staff extension, by number only: a caller ID name can be made
    up), "contact" (a saved dial-out contact) or "allow" (the allow list). None when nothing protects it."""
    if tenant is None or not key:
        return None
    found = match_call({"staff_directory": tenant.staff_directory or [],
                        "staff_extension_length": tenant.staff_extension_length,
                        "staff_strip_prefixes": tenant.staff_strip_prefixes or []}, key)
    if found.status in (RECOGNISED, AMBIGUOUS):
        return "staff"
    # Only contacts an admin added or staff dialled: a caller saved "From a call" (issue #41) is just a caller who
    # gave a name, and a spammer who once did must stay blockable.
    if any(same_number(number_key(n), key) for n in db.scalars(select(Contact.number).where(
            Contact.tenant_id == tenant.id, Contact.source.in_((SOURCE_ADMIN, SOURCE_DIAL_OUT))))):
        return "contact"
    if any(entry_matches(e, key) for e in db.scalars(select(CallBlockEntry).where(
            CallBlockEntry.tenant_id == tenant.id, CallBlockEntry.list == ALLOW))):
        return "allow"
    return None


def find_block(db: Session, tenant: Tenant, number: str | None) -> CallBlockEntry | None:
    """The blocklist entry that blocks `number` for this organisation, or None. Its own list first, then the
    platform's; a whole number before a prefix. Never one for staff, contacts or the allow list."""
    key = number_key(number)
    if not key or exempt_reason(db, tenant, key):
        return None
    entries = db.scalars(select(CallBlockEntry).where(
        or_(CallBlockEntry.tenant_id == tenant.id, CallBlockEntry.tenant_id.is_(None)),
        CallBlockEntry.list == BLOCK)).all()
    ranked = sorted(entries, key=lambda e: (e.tenant_id is None, e.kind == PREFIX, -len(e.value), e.id))
    return next((e for e in ranked if entry_matches(e, key)), None)


def is_blocked(db: Session, tenant_id: int, number: str | None) -> bool:
    """Whether calls from `number` are blocked for this organisation (its list or the platform's, less staff,
    contacts and its allow list). For other features: e.g. never save a blocked caller as a contact."""
    tenant = db.get(Tenant, tenant_id)
    return tenant is not None and find_block(db, tenant, number) is not None


# ------------------------------------------------------------------ screening a call


@dataclass(frozen=True)
class Decision:
    blocked: bool
    action: str | None = None
    message_key: str | None = None
    fallback_extension: str | None = None
    unrecorded: ai_notice.Notice | None = None  # the message wasn't recorded yet: record it, and hang up this time


def screen(db: Session, tenant: Tenant, *, caller_id: str, caller_name: str | None, call_uuid: str | None,
           live_model: str, now: datetime | None = None) -> Decision:
    """Decide a new call before the AI answers. A blocked call is logged (disposition "blocked", counted apart from
    usage) and counted on its entry; the caller commits."""
    entry = find_block(db, tenant, caller_id)
    if entry is None:
        return Decision(False)
    now = now or utcnow()
    settings = settings_of(tenant)
    action, key, unrecorded, fallback = settings.action, None, None, None
    if action == MESSAGE:
        notice = message_notice(tenant, live_model)
        if notice is not None and ai_notice.audio_ready(notice.key):
            key = notice.key
        else:
            action, unrecorded = HANG_UP, notice
    elif action == FALLBACK:
        fallback = (tenant.ai_fallback_extension or "").strip() or None
        if fallback is None:
            action = HANG_UP
    entry.blocked_calls = (entry.blocked_calls or 0) + 1
    entry.last_blocked_at = now
    exists = call_uuid and db.scalar(select(CallLog.id).where(CallLog.call_uuid == call_uuid))
    if not exists:
        call = CallLog(tenant_id=tenant.id, call_uuid=call_uuid or None, caller_id=(caller_id or "")[:64],
                       caller_id_name=(caller_name or "")[:80] or None, disposition=Disposition.blocked,
                       duration_seconds=0, started_at=now, ended_at=now, end_reason=f"blocked_{action}",
                       transfer_attempts=[])
        call_facts.fill_report_fields(call, tenant)
        db.add(call)
        call_tally.record(db, tenant, call)
    log.info("Tenant %s: blocked a call (%s entry %s, %s)", tenant.id,
             "platform" if entry.tenant_id is None else "organisation", entry.id, action)
    return Decision(True, action, key, fallback, unrecorded)


# ------------------------------------------------------------------ likely spam


def assess_spam(db: Session, tenant: Tenant, call: CallLog, *, said_anything: bool) -> str | None:
    """Flag a call being saved as likely spam (call.spam_reason) and, with auto-block on, block its number. Run
    before the call is added, so the counts are of earlier calls. Staff, contacts and allowed numbers never are."""
    if call.is_test or call.disposition == Disposition.blocked:
        return None
    key = number_key(call.caller_id)
    if key and exempt_reason(db, tenant, key):
        return None
    reason = None
    if key:
        earlier = select(func.count()).select_from(CallLog).where(
            CallLog.tenant_id == tenant.id, CallLog.caller_id == call.caller_id, CallLog.is_test.is_(False),
            CallLog.disposition != Disposition.blocked, CallLog.started_at <= call.started_at)
        if db.scalar(earlier.where(CallLog.started_at >= call.started_at - MANY_CALLS_WINDOW)) + 1 >= MANY_CALLS_COUNT:
            reason = MANY_CALLS
        elif call.duration_seconds < SHORT_SECONDS and db.scalar(earlier.where(
                CallLog.started_at >= call.started_at - SHORT_REPEAT_WINDOW,
                CallLog.duration_seconds < SHORT_SECONDS)) + 1 >= SHORT_REPEAT_CALLS:
            reason = SHORT_REPEAT
    if reason is None and not said_anything and call.duration_seconds >= NO_SPEECH_SECONDS \
            and call.disposition not in (Disposition.transferred, Disposition.voicemail):
        reason = NO_SPEECH
    call.spam_reason = reason
    if reason in AUTO_BLOCK_REASONS and settings_of(tenant).auto_block and len(key) >= MIN_NUMBER_DIGITS:
        _auto_block(db, tenant, key, call.caller_id, reason)
    return reason


def _auto_block(db: Session, tenant: Tenant, key: str, caller_id: str, reason: str) -> None:
    from backend.services import audit_service

    taken = db.scalar(select(CallBlockEntry.id).where(
        CallBlockEntry.tenant_id == tenant.id, CallBlockEntry.list == BLOCK, CallBlockEntry.kind == NUMBER,
        CallBlockEntry.value == key))
    if taken is not None or count(db, tenant.id) >= MAX_ENTRIES:
        return
    label = tidy_label(caller_id) or key
    db.add(CallBlockEntry(tenant_id=tenant.id, list=BLOCK, kind=NUMBER, value=key, label=label,
                          note=f"Likely spam: {REASON_WORDS[reason]}", source="auto", created_by="Auto-block"))
    audit_service.record(db, "call_block.auto_added", tenant_id=tenant.id, target_type="tenant",
                         target_id=tenant.id, details={"number": label, "reason": reason})


# ------------------------------------------------------------------ the lists


def count(db: Session, tenant_id: int | None) -> int:
    owner = CallBlockEntry.tenant_id.is_(None) if tenant_id is None else CallBlockEntry.tenant_id == tenant_id
    return db.scalar(select(func.count()).select_from(CallBlockEntry).where(owner)) or 0


def listed(db: Session, tenant_id: int | None) -> list[CallBlockEntry]:
    owner = CallBlockEntry.tenant_id.is_(None) if tenant_id is None else CallBlockEntry.tenant_id == tenant_id
    return list(db.scalars(select(CallBlockEntry).where(owner).order_by(
        CallBlockEntry.list, CallBlockEntry.created_at.desc(), CallBlockEntry.id.desc())))


def find(db: Session, tenant_id: int | None, entry_id: int) -> CallBlockEntry | None:
    entry = db.get(CallBlockEntry, entry_id)
    return entry if entry is not None and entry.tenant_id == tenant_id else None


def add(db: Session, tenant: Tenant | None, *, list_name: str, kind: str, number: str, note: str | None,
        source: str, created_by: str | None) -> CallBlockEntry:
    """A new entry on an organisation's list (tenant) or the platform's (None), or a 409/422 saying why not."""
    from fastapi import HTTPException, status

    tenant_id = tenant.id if tenant is not None else None
    key, label = parse_entry(number, kind)
    if count(db, tenant_id) >= MAX_ENTRIES:
        raise HTTPException(status.HTTP_409_CONFLICT, TOO_MANY)
    same = db.scalar(select(CallBlockEntry).where(
        CallBlockEntry.tenant_id.is_(None) if tenant_id is None else CallBlockEntry.tenant_id == tenant_id,
        CallBlockEntry.kind == kind, CallBlockEntry.value == key))
    if same is not None:
        where = "blocked" if same.list == BLOCK else "on the allow list"
        raise field_error("number", f"{same.label} is already {where}.", 409)
    if list_name == BLOCK and kind == NUMBER and tenant is not None:
        why = exempt_reason(db, tenant, key)
        if why is not None:
            raise field_error("number", {
                "staff": "That's a staff extension. Staff are never blocked.",
                "contact": "That number is saved in Contacts. Contacts staff dial or an admin added are never blocked.",
                "allow": "That number is on the allow list. Remove it there first.",
            }[why], 409)
    entry = CallBlockEntry(tenant_id=tenant_id, list=list_name, kind=kind, value=key, label=label,
                           note=" ".join((note or "").split())[:NOTE_MAX] or None, source=source,
                           created_by=created_by)
    db.add(entry)
    db.flush()
    return entry


def describe(entry: CallBlockEntry) -> dict:
    """What an audit line says about an entry."""
    return {"number": entry.label, "list": entry.list, "kind": entry.kind,
            **({"note": entry.note} if entry.note else {})}
