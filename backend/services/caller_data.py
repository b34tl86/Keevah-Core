"""Caller data requests (issue #37): find, export and erase everything one caller left with an organisation.

A caller is found by their phone number, read as E.164 with the organisation's country code; a number merged into the
same contact (issue #41) is the same caller. A name search only lists the numbers that gave that name, to pick one.

Each place a caller's data can be is a *finder* (FINDERS below): what the page lists, what the export file holds and
what Erase deletes. Call recordings (#32), once they exist, are one more finder there.

Erasing keeps what the organisation itself decided (contacts its staff added or dialled, its block and allow lists),
for a person to remove by hand, and the hourly call tally, which holds anonymous counts only, so the dashboard's
numbers don't change. Earlier audit lines that named the number keep what happened, with the number blanked.

The audit lines this feature writes never hold the number or the name: only `caller_ref`, a keyed hash of the number,
so two requests about the same caller can be matched up without keeping who they were.

Not legal advice: an organisation should check its process with its own counsel.
"""
import json
import logging
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property, partial
from pathlib import Path

from cryptography.fernet import InvalidToken
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from backend.database import utcnow
from backend.models import (
    Appointment,
    AuditEvent,
    CallBlockEntry,
    CallerOptOut,
    CallLog,
    Contact,
    Disposition,
    OutboundCall,
    Tenant,
    Transcript,
    WebhookDelivery,
)
from backend.models.contact import SOURCE_CALL
from backend.services import call_blocking, call_recording, call_tally, contacts, system_status
from backend.services.crypto import decrypt_value, keyed_digest
from backend.services.live_calls import registry
from backend.services.phone_numbers import e164, readable, tail

log = logging.getLogger(__name__)

ERASED = "(erased)"  # what an earlier audit line says in place of an erased caller's number or name
LISTED = 200  # rows of each kind the page lists; the counts are always complete
NAME_MIN = 2
NAME_CALLS = 500  # calls a name search reads
CHUNK = 500  # ids per DELETE, under SQLite's variable limit
DEAD_LETTERS = "*.json.enc"  # the telephony service's unsaved call records (telephony/call_session.py)

OUTCOMES = {Disposition.completed: "Answered", Disposition.transferred: "Put through",
            Disposition.voicemail: "Message taken", Disposition.abandoned: "Hung up early",
            Disposition.blocked: "Blocked"}
SOURCES = {"admin": "Added by your staff", "dial_out": "Dialled by your staff", SOURCE_CALL: "Saved from a call"}


class CallInProgress(Exception):
    """The caller is on a call right now: what it says would be saved after the erase."""


# ------------------------------------------------------------------ who


def caller_ref(tenant_id: int, number: str) -> str:
    """What audit lines say about a caller: the same for the same number, and the number can't be read back from it
    without the server's key."""
    return keyed_digest("caller-data", tenant_id, number)[:16]


def opt_out_hash(tenant_id: int, number: str) -> str:
    return keyed_digest("caller-opt-out", tenant_id, number)


def request_id() -> str:
    """Names one request in its audit line and its export file."""
    return "req_" + uuid.uuid4().hex[:12]


@dataclass
class Caller:
    """One caller of one organisation: the number asked about first, then any number merged into its contact."""
    db: Session
    tenant: Tenant
    numbers: tuple[str, ...]
    after_commit: list[Callable[[], None]] = field(default_factory=list)  # file deletions, once the rows are gone

    @property
    def number(self) -> str:
        return self.numbers[0]

    @property
    def ref(self) -> str:
        return caller_ref(self.tenant.id, self.number)

    def is_theirs(self, raw: str | None) -> bool:
        return bool(raw) and e164(raw, self.tenant.country_code) in self.numbers

    @cached_property
    def calls(self) -> list[CallLog]:
        """Every call from one of their numbers, newest first, however the caller ID was written."""
        found: dict[int, CallLog] = {}
        digits = _digits(CallLog.caller_id)
        for number in self.numbers:
            candidates = self.db.scalars(select(CallLog).where(
                CallLog.tenant_id == self.tenant.id, digits.contains(tail(number), autoescape=True)))
            found.update((c.id, c) for c in candidates if self.is_theirs(c.caller_id))
        return sorted(found.values(), key=lambda c: (c.started_at, c.id), reverse=True)

    @cached_property
    def contacts(self) -> list[Contact]:
        found = {c.id: c for n in self.numbers if (c := contacts.by_number(self.db, self.tenant.id, n)) is not None}
        return list(found.values())

    @cached_property
    def outbound_calls(self) -> list[OutboundCall]:
        """Missed calls the organisation's team made to one of their numbers (#58), newest first."""
        return list(self.db.scalars(select(OutboundCall).where(
            OutboundCall.tenant_id == self.tenant.id, OutboundCall.number_e164.in_(self.numbers))
            .order_by(OutboundCall.started_at.desc(), OutboundCall.id.desc())))

    @cached_property
    def appointments(self) -> list[Appointment]:
        """Bookings (#39) under one of their numbers, or made on one of their calls; newest first."""
        uuids = {c.call_uuid for c in self.calls if c.call_uuid}
        digits = _digits(Appointment.caller_number)
        found: dict[int, Appointment] = {}
        for number in self.numbers:
            candidates = self.db.scalars(select(Appointment).where(
                Appointment.tenant_id == self.tenant.id, digits.contains(tail(number), autoescape=True)))
            found.update((a.id, a) for a in candidates if self.is_theirs(a.caller_number))
        if uuids:
            found.update((a.id, a) for a in self.db.scalars(select(Appointment).where(
                Appointment.tenant_id == self.tenant.id, Appointment.call_uuid.in_(uuids))))
        return sorted(found.values(), key=lambda a: (a.start_at, a.id), reverse=True)


def _digits(column):
    """The column without the separators a number is written with: "+971 50 123 4567" then holds the same last nine
    digits as "0501234567"."""
    for separator in " -().":
        column = func.replace(column, separator, "")
    return column


def find_caller(db: Session, tenant: Tenant, typed: str) -> Caller | None:
    """The caller with this number, or None when it isn't a phone number."""
    number = e164(typed, tenant.country_code)
    if number is None:
        return None
    numbers = [number]
    contact = contacts.by_number(db, tenant.id, number)
    if contact is not None:
        numbers += [contact.number, *(contact.other_numbers or [])]
    return Caller(db, tenant, tuple(dict.fromkeys(numbers)))


def on_call_now(caller: Caller) -> bool:
    return any(caller.is_theirs(c.get("caller_id")) for c in registry.active(caller.tenant.id))


# ------------------------------------------------------------------ finders


@dataclass
class Found:
    """What one finder found: `items` for the page (at most LISTED), `count` of all of them, `kept` of those Erase
    leaves for a person to remove by hand, and a line saying what they are."""
    count: int
    items: list[dict] = field(default_factory=list)
    kept: int = 0
    summary: str | None = None


@dataclass(frozen=True)
class Finder:
    key: str
    label: str
    find: Callable[[Caller], Found]
    export: Callable[[Caller], list] | None = None  # None: not in the export file
    erase: Callable[[Caller], int] | None = None  # None: never erased here; returns how many went


def _item(*, when: datetime | None = None, title: str, detail: str | None = None, tags: Iterable[str] = (),
          link: str | None = None, kept: str | None = None) -> dict:
    return {"when": when, "title": title, "detail": detail, "tags": list(tags), "link": link, "kept": kept}


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def _ids_in_chunks(ids: list[int]) -> Iterable[list[int]]:
    for start in range(0, len(ids), CHUNK):
        yield ids[start:start + CHUNK]


# --- calls, with their transcripts, summaries and messages


def _department(tenant: Tenant, call: CallLog) -> str | None:
    for attempt in reversed(call.transfer_attempts or []):
        if isinstance(attempt, dict) and attempt.get("department"):
            return str(attempt["department"])
    if call.transferred_to_extension:
        return call_tally.department_name(tenant, call.transferred_to_extension)
    return None


def _transcribed(caller: Caller) -> set[int]:
    ids = [c.id for c in caller.calls]
    found: set[int] = set()
    for chunk in _ids_in_chunks(ids):
        found.update(caller.db.scalars(select(Transcript.call_log_id).where(Transcript.call_log_id.in_(chunk))
                                       .distinct()))
    return found


def _find_calls(caller: Caller) -> Found:
    transcribed = _transcribed(caller)
    items = []
    for call in caller.calls[:LISTED]:
        tags = [label for label, has in (("Transcript", call.id in transcribed), ("Summary", bool(call.ai_summary)),
                                         ("Message", bool(call.voicemail_message)), ("Test call", call.is_test)) if has]
        items.append(_item(when=call.started_at, title=OUTCOMES.get(call.disposition, str(call.disposition)),
                           detail=_department(caller.tenant, call), tags=tags, link=f"/call-logs/{call.id}"))
    calls = caller.calls
    summaries = sum(1 for c in calls if c.ai_summary)
    messages = sum(1 for c in calls if c.disposition == Disposition.voicemail)
    summary = (f"{_plural(len(calls), 'call')} · {len(transcribed):,} with a transcript · "
               f"{summaries:,} with a summary · {_plural(messages, 'message')}") if calls else None
    return Found(count=len(calls), items=items, summary=summary)


def _export_calls(caller: Caller) -> list:
    out = []
    for chunk in _ids_in_chunks([c.id for c in caller.calls]):
        calls = caller.db.scalars(select(CallLog).options(selectinload(CallLog.transcripts))
                                  .where(CallLog.id.in_(chunk)))
        for call in calls:
            out.append({
                "started_at": call.started_at, "ended_at": call.ended_at, "duration_seconds": call.duration_seconds,
                "caller_number": call.caller_id, "caller_name": call.caller_name,
                "caller_say_as": call.caller_say_as, "caller_company": call.caller_company, "reference": call.reference_number,
                "reason": call.intent_detected,
                "outcome": call.disposition.value if isinstance(call.disposition, Disposition) else call.disposition,
                "department": _department(caller.tenant, call),
                "summary": call.ai_summary, "action_items": list(call.action_items or []),
                "message": call.voicemail_message, "callback_number": call.callback_number,
                "message_returned_at": call.returned_at,
                "transcript": [{"speaker": getattr(t.speaker, "value", t.speaker), "text": t.text,
                                "at_ms": t.timestamp_ms} for t in call.transcripts],
            })
    return sorted(out, key=lambda c: c["started_at"], reverse=True)


def _erase_calls(caller: Caller) -> int:
    """The calls go, with their transcripts (a test call keeps its row, without the call: its key is SET NULL). The
    hourly tally counted each call when it was saved and holds no caller details, so it stays as it is."""
    ids = [c.id for c in caller.calls]
    recordings = [c.recording_name for c in caller.calls]  # read before the rows go
    for chunk in _ids_in_chunks(ids):
        caller.db.execute(delete(Transcript).where(Transcript.call_log_id.in_(chunk)))
        caller.db.execute(delete(CallLog).where(CallLog.id.in_(chunk)))
    # Their recordings (#32) go once the rows are committed as gone.
    caller.after_commit.append(call_recording.remove_later(caller.tenant.id, recordings))
    return len(ids)


# --- contacts


def _find_contacts(caller: Caller) -> Found:
    items, kept = [], 0
    for contact in caller.contacts:
        keep = contact.source != SOURCE_CALL or contact.kept
        kept += keep
        numbers = [readable(n) for n in (contact.number, *(contact.other_numbers or []))]
        items.append(_item(when=contact.created_at, title=contact.name, detail=", ".join(numbers),
                           tags=[SOURCES.get(contact.source, contact.source)],
                           kept="Added by your staff: remove it on Contacts if it should go" if keep else None))
    return Found(count=len(items), items=items, kept=kept)


def _export_contacts(caller: Caller) -> list:
    return [{"name": c.name, "number": c.number,
             "other_numbers": [{"number": n, "label": (c.number_labels or {}).get(n, "other").capitalize()}
                               for n in c.other_numbers or []],
             "company": c.company, "email": c.email, "job_title": c.job_title, "notes": c.notes,
             "say_as": c.say_as, "kept": bool(c.kept),
             "saved": SOURCES.get(c.source, c.source), "saved_at": c.created_at, "last_called_at": c.last_called_at,
             "times_called": c.times_called or 0} for c in caller.contacts]


def _erase_contacts(caller: Caller) -> int:
    """Contacts saved from their calls go, unless someone kept them. One an admin added or staff dialled is the
    organisation's own list: it stays, and the page says so, for a person to remove by hand."""
    ids = [c.id for c in caller.contacts if c.source == SOURCE_CALL and not c.kept]
    if ids:
        caller.db.execute(delete(Contact).where(Contact.id.in_(ids)))
    return len(ids)


# --- missed outbound calls (#58): kept 72 hours so a caller ringing back reaches the colleague who called


def _find_outbound(caller: Caller) -> Found:
    items = [_item(when=o.started_at, title="Ext " + o.extension, tags=["Missed"]) for o in caller.outbound_calls[:LISTED]]
    return Found(count=len(caller.outbound_calls), items=items)


def _export_outbound(caller: Caller) -> list:
    return [{"extension": o.extension, "number": o.number_e164, "started_at": o.started_at, "answered": o.answered}
            for o in caller.outbound_calls]


def _erase_outbound(caller: Caller) -> int:
    ids = [o.id for o in caller.outbound_calls]
    for chunk in _ids_in_chunks(ids):
        caller.db.execute(delete(OutboundCall).where(OutboundCall.id.in_(chunk)))
    return len(ids)


# --- appointments (#39): Keevah's record of bookings made on calls. The event itself is in the organisation's own
# Google or Microsoft calendar, which Keevah doesn't change here: staff delete it there.

CALENDAR_EVENTS_STAY = ("The events stay in your organisation's calendar (Google or Outlook): Erase removes Keevah's "
                        "record of them only, so delete them in the calendar too.")


def _find_appointments(caller: Caller) -> Found:
    appointments = caller.appointments
    items = [_item(when=a.start_at, title=a.type_name,
                   detail=" · ".join(filter(None, ("Cancelled" if a.status == "cancelled" else "Booked",
                                                   a.calendar_label))),
                   tags=[t for t in (a.caller_name, a.caller_email) if t]) for a in appointments[:LISTED]]
    return Found(count=len(appointments), items=items, summary=CALENDAR_EVENTS_STAY if appointments else None)


def _export_appointments(caller: Caller) -> list:
    return [{"type": a.type_name, "start": a.start_at, "end": a.end_at, "time_zone": a.time_zone,
             "status": a.status, "caller_name": a.caller_name, "caller_number": a.caller_number,
             "caller_email": a.caller_email, "notes": a.notes, "calendar": a.calendar_label,
             "booked_at": a.created_at} for a in caller.appointments]


def _erase_appointments(caller: Caller) -> int:
    ids = [a.id for a in caller.appointments]
    for chunk in _ids_in_chunks(ids):
        caller.db.execute(delete(Appointment).where(Appointment.id.in_(chunk)))
    return len(ids)


# --- block and allow lists (kept: the organisation's own decision)


def _block_entries(caller: Caller) -> list[CallBlockEntry]:
    keys = [call_blocking.number_key(n) for n in caller.numbers]
    entries = caller.db.scalars(select(CallBlockEntry).where(CallBlockEntry.tenant_id == caller.tenant.id,
                                                            CallBlockEntry.kind == call_blocking.NUMBER))
    return [e for e in entries if any(call_blocking.entry_matches(e, k) for k in keys)]


def _find_block_entries(caller: Caller) -> Found:
    entries = _block_entries(caller)
    items = [_item(when=e.created_at, title=e.label, detail="Allow list" if e.list == "allow" else "Blocklist",
                   tags=[e.note] if e.note else [],
                   kept="Your organisation's own list: remove it on Blocked numbers if it should go")
             for e in entries]
    return Found(count=len(items), items=items, kept=len(items))


# --- webhook deliveries (#40): queued, and the log of what was sent


def _deliveries(caller: Caller) -> list[WebhookDelivery]:
    """Deliveries whose event is about one of their calls or names one of their numbers. The payload is encrypted, so
    each of the organisation's deliveries is read (the log keeps 30 days)."""
    call_ids = {c.id for c in caller.calls}
    uuids = {c.call_uuid for c in caller.calls if c.call_uuid}
    found = []
    for delivery in caller.db.scalars(select(WebhookDelivery).where(WebhookDelivery.tenant_id == caller.tenant.id)):
        data = (delivery.payload or {}).get("data") or {}
        if not isinstance(data, dict):
            continue
        if (data.get("call_id") in call_ids or data.get("call_uuid") in uuids
                or any(caller.is_theirs(data.get(k)) for k in ("caller_number", "callback_number")
                       if isinstance(data.get(k), str))):
            found.append(delivery)
    return found


def _find_deliveries(caller: Caller) -> Found:
    deliveries = _deliveries(caller)
    words = {"pending": "Waiting to be sent", "delivered": "Sent", "failed": "Couldn't be sent"}
    items = [_item(when=d.created_at, title=d.event, detail=words.get(d.status, d.status)) for d in deliveries[:LISTED]]
    waiting = sum(1 for d in deliveries if d.status == "pending")
    summary = f"{waiting:,} waiting to be sent. Copies other systems already received aren't reachable from here." \
        if deliveries else None
    return Found(count=len(deliveries), items=items, summary=summary)


def _erase_deliveries(caller: Caller) -> int:
    ids = [d.id for d in _deliveries(caller)]
    for chunk in _ids_in_chunks(ids):
        caller.db.execute(delete(WebhookDelivery).where(WebhookDelivery.id.in_(chunk)))
    return len(ids)


# --- unsaved call records (the telephony service's dead letters, sent again later)


def _dead_letters(caller: Caller) -> list[tuple[Path, dict]]:
    folder = system_status.FAILED_INGEST_DIR
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.glob(DEAD_LETTERS)):
        try:
            record = json.loads(decrypt_value(path.read_text(encoding="utf-8")))
            owner, payload = record["tenant_id"], record["payload"]
        except (OSError, InvalidToken, ValueError, KeyError, TypeError):
            continue  # unreadable: not known to be this caller's
        if type(owner) is int and owner == caller.tenant.id and isinstance(payload, dict) \
                and isinstance(payload.get("caller_id"), str) and caller.is_theirs(payload["caller_id"]):
            found.append((path, payload))
    return found


def _find_dead_letters(caller: Caller) -> Found:
    letters = _dead_letters(caller)
    items = [_item(title="A call not saved yet", detail=str(p.get("started_at") or "")) for _path, p in letters]
    return Found(count=len(items), items=items)


def _export_dead_letters(caller: Caller) -> list:
    return [payload for _path, payload in _dead_letters(caller)]


def _erase_dead_letters(caller: Caller) -> int:
    paths = [path for path, _payload in _dead_letters(caller)]

    def unlink() -> None:
        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("Couldn't delete the unsaved call record %s (%s)", path.name,
                            exc.strerror or type(exc).__name__)

    caller.after_commit.append(unlink)
    return len(paths)


# --- saved report templates that name the number (deleted; they are the organisation's own filters)


def _named_templates(caller: Caller) -> list:
    from backend.services.reports import templates  # here: reports import this module's neighbours

    return templates.name_caller(caller.db, caller.tenant.id, caller.numbers, caller.is_theirs,
                               caller.tenant.country_code)


def _find_templates(caller: Caller) -> Found:
    count = len(_named_templates(caller))
    return Found(count=count, summary="Erase deletes these templates." if count else None)


def _erase_templates(caller: Caller) -> int:
    from backend.services.reports import templates

    named = _named_templates(caller)
    for template in named:
        templates.delete_template(caller.db, template)
    return len(named)


# --- background report downloads that name the number (deleted, with their files once the erase commits)


def _named_downloads(caller: Caller) -> list:
    """Downloads whose saved filters name the number (the templates' rule), or that rebuild through a template that
    does: a job on someone else's template stores the number masked. Found before the templates go (FINDERS order)."""
    from backend.services.reports import exports, templates

    names = templates.caller_matcher(caller.numbers, caller.is_theirs, caller.tenant.country_code)
    return exports.name_caller(caller.db, caller.tenant.id, names, {t.id for t in _named_templates(caller)})


def _find_downloads(caller: Caller) -> Found:
    count = len(_named_downloads(caller))
    return Found(count=count, summary="Erase deletes these downloads." if count else None)


def _erase_downloads(caller: Caller) -> int:
    from backend.services.reports import exports

    named = _named_downloads(caller)
    caller.after_commit.append(partial(exports.unlink_files, exports.forget(caller.db, named)))
    return len(named)


# --- earlier audit lines that named the number (kept, with the number blanked)

# The audit lines that can name a caller's number: contacts, the block lists and dialling out.
_AUDIT_ACTIONS = (AuditEvent.action.like("contact.%"), AuditEvent.action.like("call_block.%"),
                  AuditEvent.action == "call.dialled_out")
# A number's own name in the same details: blanked with it.
_NAMED_BY = {"number": ("name", "contact", "note"), "merged_number": ("merged",)}


def _blanked(value, caller: Caller):
    """`value` with the caller's numbers (and the names beside them) blanked; the same object when nothing was."""
    if isinstance(value, list):
        out = [_blanked(v, caller) for v in value]
        return value if all(a is b for a, b in zip(out, value, strict=True)) else out
    if not isinstance(value, dict):
        return value
    out = {k: _blanked(v, caller) for k, v in value.items()}
    for key, v in value.items():
        if isinstance(v, str) and len(v) <= 64 and caller.is_theirs(v):
            out[key] = ERASED
            for name in _NAMED_BY.get(key, ()):
                if isinstance(out.get(name), str):
                    out[name] = ERASED
    return value if all(out[k] is value[k] for k in value) else out


def _booking_blanked(details: dict, caller: Caller) -> dict:
    """An appointment's audit line (#39) names the caller, not the number: blanked when the booking is theirs."""
    ids = {a.id for a in caller.appointments}
    if details.get("appointment_id") not in ids:
        return details
    out = {k: ERASED if k in ("caller_name", "caller_email") and isinstance(v, str) else v for k, v in details.items()}
    return details if out == details else out


def _audit_lines(caller: Caller) -> list[tuple[int, dict]]:
    table = AuditEvent.__table__
    rows = caller.db.execute(select(table.c.id, table.c.action, table.c.details).where(
        table.c.tenant_id == caller.tenant.id, or_(*_AUDIT_ACTIONS, table.c.action.like("appointment.%"))))
    lines = []
    for row_id, action, details in rows:
        details = details or {}
        new = _booking_blanked(details, caller) if action.startswith("appointment.") else _blanked(details, caller)
        if new is not details:
            lines.append((row_id, new))
    return lines


def _find_audit_lines(caller: Caller) -> Found:
    lines = _audit_lines(caller)
    summary = "Erase keeps these lines, with the number blanked." if lines else None
    return Found(count=len(lines), summary=summary)


def _erase_audit_lines(caller: Caller) -> int:
    """The one change made to an earlier audit line here, as Core UPDATEs (the ORM refuses changes to audit lines, on
    purpose): what happened, who did it and when stay; the number goes."""
    table = AuditEvent.__table__
    lines = _audit_lines(caller)
    for row_id, details in lines:
        caller.db.execute(update(table).where(table.c.id == row_id).values(details=details))
    return len(lines)


# Every place a caller's data can be, in the order the page lists them. Erase does the calls last: the webhook
# deliveries and appointments are found by the calls they name. Call recordings (#32) go here as one more Finder.
FINDERS: tuple[Finder, ...] = (
    Finder("calls", "Calls, transcripts, summaries and messages", _find_calls, _export_calls, _erase_calls),
    Finder("appointments", "Appointments", _find_appointments, _export_appointments, _erase_appointments),
    Finder("contacts", "Contacts", _find_contacts, _export_contacts, _erase_contacts),
    Finder("outbound_calls", "Missed calls your team made to this number", _find_outbound, _export_outbound,
           _erase_outbound),
    Finder("block_list", "Blocked and allowed numbers", _find_block_entries),
    Finder("webhook_deliveries", "Webhook deliveries", _find_deliveries, None, _erase_deliveries),
    Finder("unsaved_calls", "Calls not saved yet", _find_dead_letters, _export_dead_letters, _erase_dead_letters),
    # Before the templates: a download on a template that names the number is found through that template
    Finder("report_downloads", "Report downloads naming the number", _find_downloads, None, _erase_downloads),
    Finder("report_templates", "Report templates naming the number", _find_templates, None, _erase_templates),
    Finder("audit_lines", "Audit log lines naming the number", _find_audit_lines, None, _erase_audit_lines),
)


# ------------------------------------------------------------------ search, export, erase


def search(caller: Caller) -> dict:
    found = []
    for finder in FINDERS:
        result = finder.find(caller)
        found.append({"key": finder.key, "label": finder.label, "count": result.count, "kept": result.kept,
                      "summary": result.summary, "items": result.items[:LISTED]})
    return {"numbers": [readable(n) for n in caller.numbers], "on_call_now": on_call_now(caller),
            "opted_out": is_opted_out(caller.db, caller.tenant.id, caller.number), "sources": found}


def counts(result: dict) -> dict[str, int]:
    return {s["key"]: s["count"] for s in result["sources"]}


def export(caller: Caller, request: str) -> dict:
    data = {finder.key: finder.export(caller) for finder in FINDERS if finder.export is not None}
    return {
        "request_id": request, "exported_at": utcnow(), "organisation": caller.tenant.name,
        "numbers": list(caller.numbers), "times": "UTC",
        "note": "Everything this organisation's Keevah holds about calls from these numbers.", **data,
    }


def erase(caller: Caller) -> dict[str, int]:
    """Delete everything about the caller (in the caller's transaction; run caller.after_commit once committed).
    Returns how many went, by kind."""
    from backend.services.reports import epoch, exports  # here: reports import this module's neighbours

    if on_call_now(caller):
        raise CallInProgress
    caller.calls  # noqa: B018 - found before anything goes, so every finder sees the same calls
    erasers = sorted((f for f in FINDERS if f.erase is not None), key=lambda f: f.key == "calls")
    erased = {finder.key: finder.erase(caller) for finder in erasers}
    # Any download built before now may hold what was erased: in this same transaction the epoch moves on (a build
    # running now is never marked ready) and every ready file of the organisation expires
    epoch.bump(caller.db, caller.tenant.id)
    caller.after_commit.append(partial(exports.unlink_files,
                                       exports.expire_ready(caller.db, caller.tenant.id, reason="erased")))
    return erased


def by_name(db: Session, tenant: Tenant, name: str) -> list[dict]:
    """The numbers that gave this name on a call (case doesn't matter), or are saved as a contact by it: one row each,
    to pick the caller from. Calls without a number can't be told apart, so they aren't listed."""
    pattern = "%" + name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    numbers: dict[str, dict] = {}
    calls = db.scalars(select(CallLog).where(CallLog.tenant_id == tenant.id,
                                             CallLog.caller_name.ilike(pattern, escape="\\"))
                       .order_by(CallLog.started_at.desc()).limit(NAME_CALLS))
    for call in calls:
        number = e164(call.caller_id, tenant.country_code)
        if number is None:
            continue
        row = numbers.setdefault(number, {"number": readable(number), "names": [], "calls": 0, "last_call": None})
        row["calls"] += 1
        row["last_call"] = row["last_call"] or call.started_at
        if call.caller_name and call.caller_name not in row["names"]:
            row["names"].append(call.caller_name)
    low = pattern.lower()
    saved = db.scalars(select(Contact).where(Contact.tenant_id == tenant.id, or_(
        func.lower(Contact.name).like(low, escape="\\"), func.lower(Contact.say_as).like(low, escape="\\"),
        func.lower(Contact.company).like(low, escape="\\"))))
    for contact in saved:
        row = numbers.setdefault(contact.number, {"number": readable(contact.number), "names": [], "calls": 0,
                                                  "last_call": None})
        if contact.name not in row["names"]:
            row["names"].append(contact.name)
    return sorted(numbers.values(), key=lambda r: (r["last_call"] is not None, r["last_call"] or datetime.min),
                  reverse=True)[:LISTED]


# ------------------------------------------------------------------ Don't record or transcribe this number


def is_opted_out(db: Session, tenant_id: int, number: str | None) -> bool:
    if not number:
        return False
    found = db.scalar(select(CallerOptOut.id).where(CallerOptOut.tenant_id == tenant_id,
                                                    CallerOptOut.number_hash == opt_out_hash(tenant_id, number)))
    return found is not None


OPT_OUT_CHUNK = 500  # numbers per query, well inside SQLite's bound-parameter limit


def opted_out_numbers(db: Session, tenant_id: int, numbers: Iterable[str]) -> set[str]:
    """Which of these numbers (standard form) have opted out in this organisation: one query per 500 numbers."""
    by_hash = {opt_out_hash(tenant_id, n): n for n in dict.fromkeys(numbers) if n}
    hashes = list(by_hash)
    found: set[str] = set()
    for i in range(0, len(hashes), OPT_OUT_CHUNK):
        found.update(db.scalars(select(CallerOptOut.number_hash).where(
            CallerOptOut.tenant_id == tenant_id, CallerOptOut.number_hash.in_(hashes[i:i + OPT_OUT_CHUNK]))))
    return {by_hash[h] for h in found}


def set_opt_out(caller: Caller, on: bool, who: str | None) -> bool:
    """Turn it on or off for each of the caller's numbers. Returns whether anything changed."""
    db, tenant_id = caller.db, caller.tenant.id
    hashes = [opt_out_hash(tenant_id, n) for n in caller.numbers]
    existing = set(db.scalars(select(CallerOptOut.number_hash).where(CallerOptOut.tenant_id == tenant_id,
                                                                     CallerOptOut.number_hash.in_(hashes))))
    if on:
        missing = [h for h in hashes if h not in existing]
        db.add_all(CallerOptOut(tenant_id=tenant_id, number_hash=h, created_by=who) for h in missing)
        return bool(missing)
    if existing:
        db.execute(delete(CallerOptOut).where(CallerOptOut.tenant_id == tenant_id,
                                              CallerOptOut.number_hash.in_(existing)))
    return bool(existing)


def opt_out_count(db: Session, tenant_id: int) -> int:
    return db.scalar(select(func.count()).select_from(CallerOptOut).where(CallerOptOut.tenant_id == tenant_id)) or 0


def keep_private(log: CallLog) -> None:
    """A call from a number that opted out: kept as when it was and how it ended (and the number, so a message can be
    returned), with nothing that was said: no transcript, summary, message, name or notes."""
    log.transcripts = []
    for column in ("caller_name", "caller_say_as", "caller_company", "reference_number", "ai_summary", "action_items",
                   "voicemail_message", "attention_reason", "security_flags", "languages"):
        setattr(log, column, None)
