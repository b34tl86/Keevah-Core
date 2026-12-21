"""Settings → Contacts (contacts.view, contacts.edit, contacts.delete), returning callers, and each person's dial-out
PIN (Owners, Admins and operators: Cap.DIAL_OUT_MANAGE)."""
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.permissions import Cap
from backend.services import audit_service, caller_numbers, contacts, contacts_csv, staff_pins
from backend.services.errors import field_error
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/tenants/{tenant_id}", tags=["contacts"])
MANAGE = org_scope(Cap.DIAL_OUT_MANAGE)  # dial-out switch, prefix, PINs, caller settings
VIEW = org_scope(Cap.CONTACTS_VIEW)
EDIT = org_scope(Cap.CONTACTS_EDIT)
DELETE = org_scope(Cap.CONTACTS_DELETE)
NOT_FOUND = "Contact not found"


LABELS = Literal["mobile", "office", "home", "other"]
DETAILS = ("company", "email", "job_title", "notes", "say_as")


def _blank_to_none(value):
    if isinstance(value, str):
        return value.strip() or None
    return value


# Longer than any limit: contacts.checked_details gives the friendly message for a too-long detail.
Detail = Annotated[str | None, StringConstraints(max_length=5000), BeforeValidator(_blank_to_none)]


class OtherNumber(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: Annotated[str, StringConstraints(max_length=40)]
    label: LABELS = "other"


class ContactIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(max_length=200)]
    number: Annotated[str, StringConstraints(max_length=40)]
    company: Detail = None
    email: Detail = None
    job_title: Detail = None
    notes: Detail = None
    say_as: Detail = None
    # None: a new contact has none; an existing one keeps the numbers it has (merged ones included).
    other_numbers: Annotated[list[OtherNumber], Field(max_length=20)] | None = None
    kept: bool | None = None  # None: a contact added by hand is kept; an edit leaves it as it is


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="before")
    @classmethod
    def _labelled(cls, data):
        if not isinstance(data, contacts.Contact):
            return data
        values = {name: getattr(data, name) for name in cls.model_fields if name != "other_numbers"}
        labels = data.number_labels or {}
        values["other_numbers"] = [{"number": n, "label": labels.get(n, "other")} for n in data.other_numbers or []]
        return values

    id: int
    name: str
    number: str
    created_at: datetime
    created_by: str | None
    last_dialled_at: datetime | None
    last_dialled_by: str | None
    times_dialled: int
    source: str  # "admin" | "dial_out" | "call"
    last_called_at: datetime | None
    times_called: int
    suggested_name: str | None
    other_numbers: list[OtherNumber]
    kept: bool
    company: str | None
    email: str | None
    job_title: str | None
    notes: str | None
    say_as: str | None
    suggested_say_as: str | None


class ImportProblem(BaseModel):
    row: int
    field: str
    message: str


class ImportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    added: int
    updated: int
    problems: list[ImportProblem]


class KeepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: Annotated[list[int], Field(min_length=1, max_length=500)]
    kept: bool


class MergeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    other_id: int  # merged into the contact in the path, then deleted


class SuggestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accept: bool


class CallerSettings(BaseModel):
    """Returning callers (issue #41): an organisation's switches."""
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    recognise_callers: bool
    recognise_days: Annotated[int, Field(ge=1, le=365)]
    save_caller_contacts: bool
    country_code: Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,2}$")]


class PinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(max_length=50)]
    pin: Annotated[str, Field(max_length=32, repr=False)]


def _who(scope: OrgScope) -> str:
    return scope.user.full_name or scope.user.email


def _audit(db: Session, scope: OrgScope, request: Request, action: str, details: dict) -> None:
    audit_service.record(db, action, actor=scope.user, request=request, tenant_id=scope.tenant_id,
                         target_type="tenant", target_id=scope.tenant_id, details=details)


def _found(db: Session, scope: OrgScope, contact_id: int) -> contacts.Contact:
    contact = contacts.find(db, scope.tenant_id, contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return contact


@router.get("/contacts", response_model=list[ContactOut])
def list_contacts(db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)):
    return contacts.listed(db, scope.tenant_id)


@router.get("/contacts/export")
def export_contacts(request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)):
    """Every contact as a CSV file, to keep or to edit and import again."""
    items = contacts.listed(db, scope.tenant_id)
    _audit(db, scope, request, "contacts.exported", {"rows": len(items)})
    db.commit()
    return Response(contacts_csv.write(items), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="contacts.csv"',
                             "Cache-Control": "private, no-store"})


@router.post("/contacts/import", response_model=ImportOut)
@limiter.limit("5/minute")
def import_contacts(request: Request, file: UploadFile, db: Session = Depends(get_db),
                    scope: OrgScope = Depends(EDIT)):
    """Add or update contacts from a CSV file (the export's columns; only name and number are needed). Each row is
    checked like a contact added by hand: the good rows are saved and the others come back as problems."""
    data = file.file.read(contacts_csv.MAX_BYTES + 1)  # a plain def: FastAPI runs it off the event loop
    try:
        result = contacts_csv.read(db, scope.tenant_id, data, _who(scope))
    except contacts_csv.BadFile as exc:
        raise field_error("file", str(exc), 422) from None
    _audit(db, scope, request, "contacts.imported",
           {"added": result.added, "updated": result.updated, "problems": len(result.problems)})
    db.commit()
    return result


@router.post("/contacts", response_model=ContactOut, status_code=status.HTTP_201_CREATED)
def add_contact(body: ContactIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    if contacts.count(db, scope.tenant_id) >= contacts.MAX_CONTACTS:
        raise HTTPException(status.HTTP_409_CONFLICT, contacts.TOO_MANY)
    name, number = contacts.checked(db, scope.tenant_id, body.name, body.number)
    details = contacts.checked_details(db, scope.tenant_id, body, editing=None, number=number)
    contact = contacts.Contact(tenant_id=scope.tenant_id, name=name, number=number, created_by=_who(scope),
                               source=contacts.SOURCE_ADMIN, kept=body.kept is not False, **details)
    db.add(contact)
    _audit(db, scope, request, "contact.created", {"name": name, "number": number})
    db.commit()
    db.refresh(contact)
    return contact


@router.post("/contacts/keep")
def keep_contacts(body: KeepIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    """Keep several contacts permanently (or stop keeping them) at once. Ids from another organisation are ignored."""
    found = list(db.scalars(select(contacts.Contact).where(contacts.Contact.tenant_id == scope.tenant_id,
                                                           contacts.Contact.id.in_(set(body.ids)))))
    for contact in found:
        contact.kept = body.kept
    _audit(db, scope, request, "contact.kept", {"count": len(found), "kept": body.kept})
    db.commit()
    return {"updated": len(found)}


@router.put("/contacts/{contact_id}", response_model=ContactOut)
def edit_contact(contact_id: int, body: ContactIn, request: Request, db: Session = Depends(get_db),
                 scope: OrgScope = Depends(EDIT)):
    contact = _found(db, scope, contact_id)
    name, number = contacts.checked(db, scope.tenant_id, body.name, body.number, editing=contact)
    details = contacts.checked_details(db, scope.tenant_id, body, editing=contact, number=number)
    before = {"name": contact.name, "number": contact.number}
    changed = {f for f in DETAILS if getattr(contact, f) != details[f]}
    if (contact.other_numbers, contact.number_labels) != (details["other_numbers"], details["number_labels"]):
        changed.add("other_numbers")  # the numbers or their labels
    changed = sorted(changed)
    audit = {"before": before, "after": {"name": name, "number": number}, "changed": changed}
    contact.name, contact.number = name, number
    for field, value in details.items():
        setattr(contact, field, value)
    if body.kept is not None and body.kept != contact.kept:
        contact.kept = audit["kept"] = body.kept
    if contact.suggested_name and contact.suggested_name.lower() == name.lower():
        contact.suggested_name = None
    if contact.suggested_say_as and contact.suggested_say_as.lower() == (contact.say_as or "").lower():
        contact.suggested_say_as = None
    _audit(db, scope, request, "contact.updated", audit)
    db.commit()
    db.refresh(contact)
    return contact


@router.post("/contacts/{contact_id}/suggestion", response_model=ContactOut)
def answer_suggestion(contact_id: int, body: SuggestionIn, request: Request, db: Session = Depends(get_db),
                      scope: OrgScope = Depends(EDIT)):
    """A later caller gave a different name: use it, or keep the contact's name and stop suggesting that one."""
    contact = _found(db, scope, contact_id)
    suggested = contact.suggested_name
    if suggested is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "There's no suggested name for this contact any more.")
    if body.accept:
        name, _ = contacts.checked(db, scope.tenant_id, suggested, contact.number, editing=contact)
        _audit(db, scope, request, "contact.updated",
               {"before": {"name": contact.name, "number": contact.number},
                "after": {"name": name, "number": contact.number}, "suggested": True})
        contact.name = name
    else:
        contact.dismissed_name = suggested
    contact.suggested_name = None
    db.commit()
    db.refresh(contact)
    return contact


@router.post("/contacts/{contact_id}/merge", response_model=ContactOut)
def merge_contacts(contact_id: int, body: MergeIn, request: Request, db: Session = Depends(get_db),
                   scope: OrgScope = Depends(DELETE)):
    """Two contacts for the same person: `other_id` is folded into this one (its numbers, calls and dial-outs), then
    deleted. This contact keeps its name and number."""
    contact = _found(db, scope, contact_id)
    other = contacts.find(db, scope.tenant_id, body.other_id)
    if other is None:
        raise field_error("other_id", "That contact has been deleted.", 422)
    if other is contact:
        raise field_error("other_id", "Choose a different contact to merge.", 422)
    contacts.merge(contact, other)
    _audit(db, scope, request, "contact.merged",
           {"name": contact.name, "number": contact.number, "merged": other.name, "merged_number": other.number})
    db.delete(other)
    db.commit()
    db.refresh(contact)
    return contact


@router.delete("/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contact(contact_id: int, request: Request, db: Session = Depends(get_db),
                   scope: OrgScope = Depends(DELETE)):
    contact = _found(db, scope, contact_id)
    _audit(db, scope, request, "contact.deleted", {"name": contact.name, "number": contact.number})
    db.delete(contact)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/caller-settings", response_model=CallerSettings)
def get_caller_settings(scope: OrgScope = Depends(MANAGE)):
    return scope.tenant


@router.put("/caller-settings", response_model=CallerSettings)
def set_caller_settings(body: CallerSettings, request: Request, db: Session = Depends(get_db),
                        scope: OrgScope = Depends(MANAGE)):
    tenant = scope.tenant
    changes = {}
    for field, value in body.model_dump().items():
        if getattr(tenant, field) != value:
            changes[field] = [getattr(tenant, field), value]
            setattr(tenant, field, value)
    if changes:
        _audit(db, scope, request, "contacts.caller_settings_changed", {"changes": changes})
    if "country_code" in changes:  # local numbers now read differently: every call's number is filled again
        caller_numbers.restart(db)
    db.commit()
    return tenant


@router.put("/staff-pins", status_code=status.HTTP_204_NO_CONTENT)
def set_staff_pin(body: PinIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    """For someone on the saved staff list. The PIN is never stored or audited as typed."""
    if body.name not in staff_pins.staff_names(scope.tenant):
        raise field_error("name", f"There's no one called {body.name} on the saved staff list.", 422)
    if problem := staff_pins.pin_problem(body.pin):
        raise field_error("pin", problem, 422)
    staff_pins.set_pin(db, scope.tenant, body.name, body.pin)
    _audit(db, scope, request, "staff.pin_set", {"person": body.name})
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/staff-pins/{name}", status_code=status.HTTP_204_NO_CONTENT)
def remove_staff_pin(name: str, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    if staff_pins.remove_pin(db, scope.tenant_id, name):
        _audit(db, scope, request, "staff.pin_removed", {"person": name})
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
