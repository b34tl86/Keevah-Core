"""Returning callers (issue #41): who a caller ID belongs to, for Keeva at the start of a call, and saving callers who
give their name as contacts after it.

At the start of a call the number is looked up in Contacts first (so recognition outlasts the look-back period and data
retention), then in the organisation's recent calls. Keeva is told only what's safe on an unconfirmed caller ID: a
name, and whether a message they left is still waiting to be returned (when, and for which department). Never what
was said, never a transcript.

After a call, a caller who gave their name is saved as a contact marked From a call. A number that's already a contact
keeps its name: a different one is only suggested, for an admin to accept or dismiss. Staff extensions and blocked
numbers are never saved.
"""
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import CallLog, Contact, Disposition, Tenant
from backend.services import phone_numbers
from backend.models.contact import SOURCE_CALL
from backend.services import contacts, local_time
from backend.services.phone_numbers import e164, tail

log = logging.getLogger(__name__)

LOOK_BACK_CHOICES = (7, 14, 30, 60, 90, 180, 365)
MAX_CANDIDATES = 200  # calls a look-up reads; plenty for one number's recent calls
STAFF_MATCHES = ("recognised", "ambiguous")


def is_blocked(db: Session, tenant_id: int, number: str) -> bool:
    """Whether the organisation has blocked this number (issue #35). Blocked numbers are never saved as contacts."""
    from backend.services import call_blocking

    return call_blocking.is_blocked(db, tenant_id, number)


def number_of(tenant: Tenant, caller_id: str | None) -> str | None:
    """The caller ID as E.164, read with the organisation's country code."""
    return e164(caller_id, tenant.country_code)


def recent_calls(db: Session, tenant: Tenant, number: str, since: datetime) -> list[CallLog]:
    """This number's calls since `since`, newest first, however the caller ID was written."""
    candidates = db.scalars(
        select(CallLog).where(CallLog.tenant_id == tenant.id, CallLog.is_test.is_(False), CallLog.started_at >= since,
                              CallLog.caller_id.contains(tail(number), autoescape=True))
        .order_by(CallLog.started_at.desc()).limit(MAX_CANDIDATES))
    return [c for c in candidates if number_of(tenant, c.caller_id) == number]


def _department(call: CallLog) -> str | None:
    """The department the call was last offered to, which has the message."""
    for attempt in reversed(call.transfer_attempts or []):
        if isinstance(attempt, dict) and attempt.get("department"):
            return str(attempt["department"])
    return None


def _when(started_at: datetime, tenant: Tenant, now: datetime) -> str:
    """"today", "yesterday", "on Monday" within the week, otherwise "on 3 November", in the organisation's own days."""
    tz = local_time.zone(tenant.time_zone or "UTC")
    day = started_at.replace(tzinfo=UTC).astimezone(tz).date()
    today = now.replace(tzinfo=UTC).astimezone(tz).date()
    ago = (today - day).days
    if ago <= 0:
        return "today"
    if ago == 1:
        return "yesterday"
    if ago < 7:
        return f"on {day.strftime('%A')}"
    return f"on {day.day} {day.strftime('%B')}"


def is_shared_number(tenant: Tenant, caller_id: str | None, contact: Contact | None = None) -> tuple[phone_numbers.LineType, bool]:
    """Classify the line and return whether callers from it must not be identified by name upfront (#80)."""
    ltype = phone_numbers.line_type(caller_id, tenant.country_code)
    if contact is not None:
        return ltype, bool(contact.shared_number)
    if ltype == "international":
        return ltype, True
    if ltype == "landline":
        return ltype, not bool(getattr(tenant, "recognise_landline_callers", False))
    return ltype, False


def _record_shared_name(contact: Contact, given: str, when: datetime) -> None:
    entries = list(contact.shared_names or [])
    stamp = when.isoformat()
    low = given.lower()
    entries = [e for e in entries if str(e.get("name") or "").lower() != low]
    entries.insert(0, {"name": given, "last_called_at": stamp})
    contact.shared_names = entries[:50]


def context(db: Session, tenant: Tenant, caller_id: str | None, now: datetime | None = None) -> dict | None:
    """What Keeva may know about this caller at the start of a call, or None for a caller who isn't recognised (or when
    the organisation has it turned off). For landlines / shared numbers (#80), never returns name or open_message."""
    if not tenant.recognise_callers:
        return None
    number = number_of(tenant, caller_id)
    if number is None:
        return None
    now = now or utcnow()
    contact = contacts.by_number(db, tenant.id, number)
    ltype, shared = is_shared_number(tenant, caller_id, contact)
    if shared:
        return {"line_type": ltype, "shared": True}
    calls = recent_calls(db, tenant, number, now - timedelta(days=tenant.recognise_days or 30))
    if contact is None and not calls:
        return None
    name = contact.name if contact is not None else next((c.caller_name for c in calls if c.caller_name), None)
    waiting = next((c for c in calls if c.disposition == Disposition.voicemail and c.returned_at is None), None)
    message = {"when": _when(waiting.started_at, tenant, now), "department": _department(waiting)} if waiting else None
    return {"name": name, "open_message": message, "say_as": contact.say_as if contact is not None else None,
            "company": contact.company if contact is not None else None}


def confirm_shared_caller(db: Session, tenant: Tenant, caller_id: str | None, given_name: str,
                          now: datetime | None = None) -> dict:
    """Match a caller's spoken name against a shared/landline contact without exposing unconfirmed names (#80)."""
    given = contacts.tidy(given_name)
    number = number_of(tenant, caller_id)
    if not given or number is None or not tenant.recognise_callers:
        return {"matched": False}
    now = now or utcnow()
    contact = contacts.by_number(db, tenant.id, number)
    calls = recent_calls(db, tenant, number, now - timedelta(days=tenant.recognise_days or 30))
    low = given.lower()
    matched_name = None
    if contact is not None:
        if contact.name.lower() == low:
            matched_name = contact.name
        else:
            for entry in contact.shared_names or []:
                if str(entry.get("name") or "").lower() == low:
                    matched_name = str(entry["name"])
                    break
    if matched_name is None:
        for c in calls:
            if c.caller_name and c.caller_name.strip().lower() == low:
                matched_name = c.caller_name.strip()
                break
    if matched_name is None:
        return {"matched": False}
    waiting = next((c for c in calls if c.disposition == Disposition.voicemail and c.returned_at is None), None)
    message = {"when": _when(waiting.started_at, tenant, now), "department": _department(waiting)} if waiting else None
    return {
        "matched": True,
        "name": matched_name,
        "say_as": contact.say_as if contact is not None else None,
        "company": contact.company if contact is not None else None,
        "open_message": message,
    }


def after_call(db: Session, tenant: Tenant, call: CallLog) -> None:
    """A finished call: counted on the caller's contact, or, when they gave their name, saved as a new one."""
    if call.is_test or call.staff_match in STAFF_MATCHES:
        return  # a test call, or a member of staff on their extension
    if not call.caller_line_type:
        call.caller_line_type = phone_numbers.line_type(call.caller_id, tenant.country_code)
    number = number_of(tenant, call.caller_id)
    if number is None or is_blocked(db, tenant.id, number):
        return
    given = contacts.tidy(call.caller_name)
    if given and contacts.name_problem(given):
        given = ""
    contact = contacts.by_number(db, tenant.id, number)
    ltype = phone_numbers.line_type(call.caller_id, tenant.country_code)
    if contact is None:
        if not (tenant.save_caller_contacts and given):
            return
        if contacts.count(db, tenant.id, (SOURCE_CALL,)) >= contacts.MAX_CALLER_CONTACTS:
            log.warning("Tenant %s: %s caller contacts already; not saving another", tenant.id,
                        contacts.MAX_CALLER_CONTACTS)
            return
        is_shared = ltype in ("landline", "international")
        contact = Contact(tenant_id=tenant.id, name=contacts.unique_name(db, tenant.id, given, number), number=number,
                          source=SOURCE_CALL, created_by=None, times_called=0, shared_number=is_shared)
        if is_shared:
            _record_shared_name(contact, given, call.started_at)
        db.add(contact)
    elif contact.shared_number:
        if given:
            _record_shared_name(contact, given, call.started_at)
    elif given and given.lower() not in {contact.name.lower(), (contact.dismissed_name or "").lower()}:
        contact.suggested_name = given  # never overwritten: an admin accepts or dismisses it
    said = (call.caller_say_as or "").strip()
    if said and said.lower() not in {(contact.say_as or "").lower(), (contact.dismissed_say_as or "").lower()}:
        contact.suggested_say_as = said
    contact.times_called = (contact.times_called or 0) + 1
    if contact.last_called_at is None or call.started_at > contact.last_called_at:
        contact.last_called_at = call.started_at
    db.flush()
