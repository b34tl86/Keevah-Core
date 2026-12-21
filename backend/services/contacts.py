"""An organisation's contact list: names and numbers. Admins add and edit them in the dashboard; a number staff have
Keevah dial is saved here with the name they gave, so next time they can ask for it by name; and a caller who gives
their name on a call is saved too (services/returning_callers.py), so Keeva knows them next time. Numbers are unique
per organisation (a merged contact's other numbers included), and so are names (ignoring case)."""
import unicodedata
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import Contact
from backend.models.contact import SOURCE_ADMIN, SOURCE_CALL, SOURCE_DIAL_OUT
from backend.services.errors import field_error
from backend.services.imports import validators
from backend.services.phone_numbers import e164 as to_e164
from backend.services.phone_numbers import readable, uae_number

MAX_CONTACTS = 1000  # added by an admin or dialled by staff
MAX_CALLER_CONTACTS = 5000  # saved from calls; data retention keeps the list to the organisation's recent callers
NAME_MAX = 80
NAME_EXTRA = set(" .'-&,()")
NO_NAME = "Enter a name."
BAD_NAME = "Use letters, digits, spaces and . ' - & , ( ) only, up to 80 characters."
BAD_NUMBER = "Enter a UAE mobile or landline number, like 050 123 4567."
TOO_MANY = "Up to 1,000 contacts."
DETAIL_FIELDS = ("company", "email", "job_title", "notes", "say_as")
COMPANY_MAX, TITLE_MAX, NOTES_MAX, SAY_AS_MAX, MAX_OTHER_NUMBERS = 120, 80, 1000, 60, 4
BAD_EMAIL = "Enter an email address like name@example.com"
MAX_NAME_SOUNDS = 100  # how an organisation says names: a list beside the contacts
BAD_SAY_AS = "Use letters only, as it should sound, for example Yohann"
DIALLABLE = (SOURCE_ADMIN, SOURCE_DIAL_OUT)


def tidy(name: str | None) -> str:
    return " ".join((name or "").split())


def name_problem(name: str) -> str | None:
    if not name:
        return NO_NAME
    ok = len(name) <= NAME_MAX and name[0].isalnum() and all(
        ch.isalnum() or unicodedata.category(ch).startswith("M") or ch in NAME_EXTRA for ch in name)
    return None if ok else BAD_NAME


def listed(db: Session, tenant_id: int, sources: tuple[str, ...] | None = None) -> list[Contact]:
    query = select(Contact).where(Contact.tenant_id == tenant_id)
    if sources is not None:
        query = query.where(Contact.source.in_(sources))
    return list(db.scalars(query.order_by(func.lower(Contact.name))))


def _by_name(db: Session, tenant_id: int, name: str) -> Contact | None:
    return db.scalar(select(Contact).where(Contact.tenant_id == tenant_id, func.lower(Contact.name) == name.lower()))


def by_number(db: Session, tenant_id: int, number: str) -> Contact | None:
    """The contact with this E.164 number, as its own number or one merged into it. Caller data search, export and
    erase (#37) find a caller's contact here."""
    found = db.scalar(select(Contact).where(Contact.tenant_id == tenant_id, Contact.number == number))
    if found is not None:
        return found
    merged = db.scalars(select(Contact).where(Contact.tenant_id == tenant_id, Contact.other_numbers.is_not(None)))
    return next((c for c in merged if number in (c.other_numbers or [])), None)


def checked(db: Session, tenant_id: int, name: str, number: str, *, editing: Contact | None = None) -> tuple[str, str]:
    """(name, E.164 number), or a 422 under the field that's wrong. A new number must be a UAE one (staff may dial
    it); a contact saved from a call keeps its own number, from any country, when only its name changes."""
    name = tidy(name)
    if problem := name_problem(name):
        raise field_error("name", problem, 422)
    e164 = uae_number(number)
    if e164 is None and editing is not None and to_e164(number) == editing.number:
        e164 = editing.number
    if e164 is None:
        raise field_error("number", BAD_NUMBER, 422)
    same_name = _by_name(db, tenant_id, name)
    if same_name is not None and same_name is not editing:
        raise field_error("name", f"There's already a contact called {same_name.name}.", 422)
    same_number = by_number(db, tenant_id, e164)
    if same_number is not None and same_number is not editing:
        raise field_error("number", f"{readable(e164)} is already saved as {same_number.name}.", 422)
    return name, e164


def say_as_problem(text: str) -> str | None:
    """How the receptionist says a name goes into her prompt, so it is plain: letters of any script (with their marks),
    spaces, ' and -, from a letter, up to 60 characters. Mirrors telephony's _plain_name."""
    ok = 1 <= len(text) <= SAY_AS_MAX and text[0].isalpha() and all(
        ch.isalpha() or unicodedata.category(ch).startswith("M") or ch in " '-" for ch in text)
    return None if ok else BAD_SAY_AS


def _blank_to_none(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def checked_details(db: Session, tenant_id: int, payload, *, editing: Contact | None, number: str) -> dict:
    """The new fields of a contact, cleaned: company, email, job_title, notes, say_as, and `other_numbers` (E.164) with
    their `number_labels`; or a 422 under the field that's wrong. `number` is the contact's own main number (E.164).
    Without other numbers in the payload, an existing contact keeps the ones it has."""
    out: dict = {}
    if editing is not None:  # a detail the request leaves out stays as it is; only one sent (blank or null) changes
        out = {f: getattr(editing, f) for f in DETAIL_FIELDS if f not in payload.model_fields_set}
    for field, limit in (("company", COMPANY_MAX), ("job_title", TITLE_MAX), ("notes", NOTES_MAX)):
        if field in out:
            continue
        value = _blank_to_none(getattr(payload, field))
        if value is not None and len(value) > limit:
            raise field_error(field, f"Use up to {limit} characters.", 422)
        out[field] = value
    if "email" not in out:
        email = _blank_to_none(payload.email)
        if email is not None and (email := validators.email(email)) is None:
            raise field_error("email", BAD_EMAIL, 422)
        out["email"] = email
    if "say_as" not in out:
        say_as = tidy(payload.say_as) or None
        if say_as is not None and (problem := say_as_problem(say_as)):
            raise field_error("say_as", problem, 422)
        out["say_as"] = say_as

    given = payload.other_numbers
    if given is None:
        if editing is not None:  # as they are, less the main number if it was moved onto one of them
            kept_numbers = [n for n in editing.other_numbers or [] if n != number]
            labels = {n: lab for n, lab in (editing.number_labels or {}).items() if n in kept_numbers}
            out["other_numbers"], out["number_labels"] = kept_numbers or None, labels or None
        else:
            out["other_numbers"], out["number_labels"] = None, None
        return out
    # Merging can leave a contact with more than the limit: it may keep what it has, but not grow past it.
    allowed = max(MAX_OTHER_NUMBERS, len(editing.other_numbers or []) if editing is not None else 0)
    if len(given) > allowed:
        raise field_error("other_numbers", f"Up to {allowed} other numbers", 422)
    numbers: list[str] = []
    labels: dict[str, str] = {}
    for i, item in enumerate(given):
        field = f"other_numbers.{i}"
        e164 = uae_number(item.number)
        if e164 is None and editing is not None and to_e164(item.number) in (editing.other_numbers or []):
            e164 = to_e164(item.number)  # merged in from a call: any country, kept as it is
        if e164 is None:
            raise field_error(field, BAD_NUMBER, 422)
        if e164 in numbers:
            raise field_error(field, "This number is listed twice", 422)
        owner = by_number(db, tenant_id, e164)
        if e164 == number and editing is not None and number in (editing.other_numbers or []):
            continue  # the main number was moved onto one of this contact's own other numbers
        if e164 == number:
            raise field_error(field, "This is the contact's main number", 422)
        if owner is not None and owner is not editing:
            raise field_error(field, f"This number is already saved for {owner.name}", 422)
        numbers.append(e164)
        if item.label != "other":
            labels[e164] = item.label
    out["other_numbers"], out["number_labels"] = numbers or None, labels or None
    return out


def count(db: Session, tenant_id: int, sources: tuple[str, ...] = DIALLABLE) -> int:
    return db.scalar(select(func.count()).select_from(Contact).where(
        Contact.tenant_id == tenant_id, Contact.source.in_(sources))) or 0


def find(db: Session, tenant_id: int, contact_id: int) -> Contact | None:
    contact = db.get(Contact, contact_id)
    return contact if contact is not None and contact.tenant_id == tenant_id else None


def unique_name(db: Session, tenant_id: int, name: str | None, number: str) -> str:
    """The name to save a new contact under: as given, or with the number after it when another contact has it (or
    just the number when there's no usable name)."""
    given = tidy(name)
    if not given or name_problem(given) or _by_name(db, tenant_id, given):
        given = f"{given} ({readable(number)})" if given and not name_problem(given) else readable(number)
        given = given[:NAME_MAX]
    return given


def record_dialled(db: Session, tenant_id: int, number: str, name: str | None, staff: str,
                   now: datetime) -> str | None:
    """Staff had Keevah dial `number` (E.164): count it on its contact, or save a new one with the name they gave
    (or the number itself). The contact's name, or None when the list is full (the call is still made)."""
    contact = by_number(db, tenant_id, number)
    if contact is None:
        if count(db, tenant_id) >= MAX_CONTACTS:
            return None
        contact = Contact(tenant_id=tenant_id, name=unique_name(db, tenant_id, name, number), number=number,
                          created_by=staff, source=SOURCE_DIAL_OUT)
        db.add(contact)
    contact.last_dialled_at, contact.last_dialled_by = now, staff
    contact.times_dialled = (contact.times_dialled or 0) + 1
    db.flush()
    return contact.name


def merge(contact: Contact, other: Contact) -> None:
    """Fold `other` (the same person on another number) into `contact`: its numbers are recognised as `contact`, and
    its calls and dial-outs are counted there. The caller deletes `other`."""
    numbers = [n for n in [*(contact.other_numbers or []), other.number, *(other.other_numbers or [])]
               if n != contact.number]
    contact.other_numbers = list(dict.fromkeys(numbers)) or None
    labels = {n: label for n, label in {**(other.number_labels or {}), **(contact.number_labels or {})}.items()
              if n in (contact.other_numbers or [])}
    contact.number_labels = labels or None
    for field in ("company", "email", "job_title", "notes", "say_as"):  # a detail this contact lacks comes across
        if not getattr(contact, field) and getattr(other, field):
            setattr(contact, field, getattr(other, field))
    contact.kept = bool(contact.kept or other.kept)
    contact.times_called = (contact.times_called or 0) + (other.times_called or 0)
    contact.times_dialled = (contact.times_dialled or 0) + (other.times_dialled or 0)
    contact.last_called_at = max(filter(None, (contact.last_called_at, other.last_called_at)), default=None)
    if other.last_dialled_at and (contact.last_dialled_at is None or other.last_dialled_at > contact.last_dialled_at):
        contact.last_dialled_at, contact.last_dialled_by = other.last_dialled_at, other.last_dialled_by
    if contact.suggested_name is None and other.suggested_name and other.suggested_name.lower() != contact.name.lower():
        contact.suggested_name = other.suggested_name


def _by_number(db: Session, tenant_id: int, numbers) -> dict[str, Contact]:
    """{E.164 number: the contact} for the numbers that are contacts, own number or merged in."""
    wanted = {n for n in numbers if n}
    if not wanted:
        return {}
    found = list(db.scalars(select(Contact).where(Contact.tenant_id == tenant_id, Contact.number.in_(wanted))))
    for contact in db.scalars(select(Contact).where(Contact.tenant_id == tenant_id, Contact.other_numbers.is_not(None))):
        if wanted.intersection(contact.other_numbers or []):
            found.append(contact)
    out: dict[str, Contact] = {}
    for contact in found:
        for number in (contact.number, *(contact.other_numbers or [])):
            if number in wanted:
                out.setdefault(number, contact)
    return out


def names_for(db: Session, tenant_id: int, numbers) -> dict[str, str]:
    """{E.164 number: the contact's name} for the numbers that are contacts, own number or merged in. A contact saved
    with just a number as its name has no name to show, so it is left out."""
    return {n: c.name for n, c in _by_number(db, tenant_id, numbers).items() if any(ch.isalpha() for ch in c.name)}


def companies_for(db: Session, tenant_id: int, numbers) -> dict[str, str]:
    """{E.164 number: the contact's company} for the contacts that have one."""
    return {n: c.company for n, c in _by_number(db, tenant_id, numbers).items() if c.company}
