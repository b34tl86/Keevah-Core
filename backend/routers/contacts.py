"""Settings → Contacts, and each person's dial-out PIN (Owners, Admins and operators: Cap.DIAL_OUT_MANAGE)."""
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from backend.dependencies import get_db, org_scope
from backend.permissions import Cap
from backend.services import audit_service, contacts, staff_pins
from backend.services.errors import field_error
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/tenants/{tenant_id}", tags=["contacts"])
MANAGE = org_scope(Cap.DIAL_OUT_MANAGE)


class ContactIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(max_length=200)]
    number: Annotated[str, StringConstraints(max_length=40)]


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    number: str
    created_at: datetime
    created_by: str | None
    last_dialled_at: datetime | None
    last_dialled_by: str | None
    times_dialled: int


class PinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(max_length=50)]
    pin: Annotated[str, Field(max_length=32, repr=False)]


def _who(scope: OrgScope) -> str:
    return scope.user.full_name or scope.user.email


def _audit(db: Session, scope: OrgScope, request: Request, action: str, details: dict) -> None:
    audit_service.record(db, action, actor=scope.user, request=request, tenant_id=scope.tenant_id,
                         target_type="tenant", target_id=scope.tenant_id, details=details)


@router.get("/contacts", response_model=list[ContactOut])
def list_contacts(db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    return contacts.listed(db, scope.tenant_id)


@router.post("/contacts", response_model=ContactOut, status_code=status.HTTP_201_CREATED)
def add_contact(body: ContactIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    if contacts.count(db, scope.tenant_id) >= contacts.MAX_CONTACTS:
        raise HTTPException(status.HTTP_409_CONFLICT, contacts.TOO_MANY)
    name, number = contacts.checked(db, scope.tenant_id, body.name, body.number)
    contact = contacts.Contact(tenant_id=scope.tenant_id, name=name, number=number, created_by=_who(scope))
    db.add(contact)
    _audit(db, scope, request, "contact.created", {"name": name, "number": number})
    db.commit()
    db.refresh(contact)
    return contact


@router.put("/contacts/{contact_id}", response_model=ContactOut)
def edit_contact(contact_id: int, body: ContactIn, request: Request, db: Session = Depends(get_db),
                 scope: OrgScope = Depends(MANAGE)):
    contact = contacts.find(db, scope.tenant_id, contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    name, number = contacts.checked(db, scope.tenant_id, body.name, body.number, editing=contact)
    before = {"name": contact.name, "number": contact.number}
    contact.name, contact.number = name, number
    _audit(db, scope, request, "contact.updated", {"before": before, "after": {"name": name, "number": number}})
    db.commit()
    db.refresh(contact)
    return contact


@router.delete("/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contact(contact_id: int, request: Request, db: Session = Depends(get_db),
                   scope: OrgScope = Depends(MANAGE)):
    contact = contacts.find(db, scope.tenant_id, contact_id)
    if contact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found")
    _audit(db, scope, request, "contact.deleted", {"name": contact.name, "number": contact.number})
    db.delete(contact)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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
