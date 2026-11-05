"""An organisation's contact list: names and UAE numbers its staff dial out to. Admins add and edit them in the
dashboard; a number staff have Keevah dial is saved here with the name they gave, so next time they can ask for it by
name. Numbers are unique per organisation, and so are names (ignoring case)."""
import unicodedata
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import Contact
from backend.services.errors import field_error
from backend.services.phone_numbers import national, uae_number

MAX_CONTACTS = 1000
NAME_MAX = 80
NAME_EXTRA = set(" .'-&,()")
NO_NAME = "Enter a name."
BAD_NAME = "Use letters, digits, spaces and . ' - & , ( ) only, up to 80 characters."
BAD_NUMBER = "Enter a UAE mobile or landline number, like 050 123 4567."
TOO_MANY = "Up to 1,000 contacts."


def tidy(name: str | None) -> str:
    return " ".join((name or "").split())


def name_problem(name: str) -> str | None:
    if not name:
        return NO_NAME
    ok = len(name) <= NAME_MAX and name[0].isalnum() and all(
        ch.isalnum() or unicodedata.category(ch).startswith("M") or ch in NAME_EXTRA for ch in name)
    return None if ok else BAD_NAME


def listed(db: Session, tenant_id: int) -> list[Contact]:
    return list(db.scalars(select(Contact).where(Contact.tenant_id == tenant_id).order_by(func.lower(Contact.name))))


def _by_name(db: Session, tenant_id: int, name: str) -> Contact | None:
    return db.scalar(select(Contact).where(Contact.tenant_id == tenant_id, func.lower(Contact.name) == name.lower()))


def _by_number(db: Session, tenant_id: int, number: str) -> Contact | None:
    return db.scalar(select(Contact).where(Contact.tenant_id == tenant_id, Contact.number == number))


def checked(db: Session, tenant_id: int, name: str, number: str, *, editing: Contact | None = None) -> tuple[str, str]:
    """(name, E.164 number), or a 422 under the field that's wrong."""
    name = tidy(name)
    if problem := name_problem(name):
        raise field_error("name", problem, 422)
    e164 = uae_number(number)
    if e164 is None:
        raise field_error("number", BAD_NUMBER, 422)
    same_name = _by_name(db, tenant_id, name)
    if same_name is not None and same_name is not editing:
        raise field_error("name", f"There's already a contact called {same_name.name}.", 422)
    same_number = _by_number(db, tenant_id, e164)
    if same_number is not None and same_number is not editing:
        raise field_error("number", f"{national(e164)} is already saved as {same_number.name}.", 422)
    return name, e164


def count(db: Session, tenant_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Contact).where(Contact.tenant_id == tenant_id)) or 0


def find(db: Session, tenant_id: int, contact_id: int) -> Contact | None:
    contact = db.get(Contact, contact_id)
    return contact if contact is not None and contact.tenant_id == tenant_id else None


def record_dialled(db: Session, tenant_id: int, number: str, name: str | None, staff: str,
                   now: datetime) -> str | None:
    """Staff had Keevah dial `number` (E.164): count it on its contact, or save a new one with the name they gave
    (or the number itself). The contact's name, or None when the list is full (the call is still made)."""
    contact = _by_number(db, tenant_id, number)
    if contact is None:
        if count(db, tenant_id) >= MAX_CONTACTS:
            return None
        given = tidy(name)
        if not given or name_problem(given) or _by_name(db, tenant_id, given):
            # No usable name, or another number has it: keep both told apart by the number.
            given = f"{given} ({national(number)})" if given and not name_problem(given) else national(number)
            given = given[:NAME_MAX]
        contact = Contact(tenant_id=tenant_id, name=given, number=number, created_by=staff)
        db.add(contact)
    contact.last_dialled_at, contact.last_dialled_by = now, staff
    contact.times_dialled = (contact.times_dialled or 0) + 1
    db.flush()
    return contact.name
