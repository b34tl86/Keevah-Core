"""Uploading members: Name, Email, Role, Extension and Departments (";"-separated, blank for every department).

Rows are matched by email. Preview works out what each row would do with the same rules as inviting someone or
changing their access by hand (the role ceiling, managing their current role, your own row, departments, the last
Owner) and stores nothing. Apply works it out again from the file it is sent, then goes through
memberships.add_member and update_member one row at a time, so every rule applies again there. add_member commits
per row: Apply isn't one transaction, and reports each row that didn't go through.
A blank Extension keeps the stored extension.
"""
import logging
from typing import Literal

from fastapi import BackgroundTasks, HTTPException
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from backend.models import Membership, Tenant, User, UserRole
from backend.permissions import Access, Cap, can_grant, can_manage, normalise_access
from backend.schemas.common import Name
from backend.schemas.member import MemberInvite, MemberUpdate
from backend.services import audit_service, memberships, roles
from backend.services.imports import validators
from backend.services.imports.departments import normalise_department
from backend.services.scope import OrgScope

COLUMNS = ["Name", "Email", "Role", "Extension", "Departments"]
REQUIRED = {"Name", "Email", "Role"}

BAD_EMAIL = "That isn't an email address."
BAD_NAME = "Enter the person's name, up to 200 characters."
BAD_EXTENSION = "Extensions are digits only."
CHOOSE_ROLE = "Choose a role."
NO_ROLE = "There's no role called {name}."
NO_CHANGE_RIGHT = "You can't change existing members' access."
SELF = "Change your own access from another Owner or Admin."
TWICE = "Appears twice in this file."
NAME_BY_PERSON = "Name changes are made by the person."
MAX_NEW = 200  # each new member is a password hash, a commit and an invite email
TOO_MANY_NEW = "Invite at most 200 new members in one file."
NOT_SAVED = "Couldn't save this row. Try again."

logger = logging.getLogger(__name__)

_NAME = TypeAdapter(Name)


def _departments(cell: str, tenant: Tenant) -> tuple[list[str] | None, str | None]:
    """The department keys named (None: blank, every department), or the error for the first unknown one."""
    names = [n.strip() for n in cell.split(";") if n.strip()]
    if not names:
        return None, None
    keys: list[str] = []
    for name in names:
        key = normalise_department(name)
        if key is None or key not in (tenant.department_extensions or {}):
            return None, memberships.UNKNOWN_DEPARTMENT.format(name=name)
        if key not in keys:
            keys.append(key)
    return sorted(keys), None


def _existing(db: Session, tenant_id: int) -> dict[str, Membership]:
    """This organisation's memberships, in any state, by lower-cased email."""
    rows = db.scalars(select(Membership).where(Membership.tenant_id == tenant_id)
                      .options(selectinload(Membership.user)))
    return {m.user.email.lower(): m for m in rows}


def _is_active_owner(db: Session, membership: Membership) -> bool:
    """What memberships.active_owner_count counts."""
    return (roles.spec_of(db, membership).is_owner and membership.is_active and membership.accepted_at is not None
            and membership.user.is_active)


def _classify(db: Session, scope: OrgScope, rows) -> list[dict]:
    """Each row with its status, reason and what Apply would send. Nothing is saved."""
    tenant = scope.tenant
    by_name = {r.name.casefold(): r for r in roles.visible(db, tenant.id)}
    existing = _existing(db, tenant.id)
    may_change = scope.is_operator or scope.can(Cap.MEMBERS_CHANGE_ROLE)
    owners_left = memberships.active_owner_count(db, tenant.id)
    seen: set[str] = set()
    new_rows = 0
    out = []
    for line, cells in rows:
        values = {c: cells.get(c, "") for c in COLUMNS}
        entry = {"line": line, "status": "error", "reason": None, "values": values}
        out.append(entry)
        email = validators.email(values["Email"])
        if email is None:
            entry["reason"] = BAD_EMAIL
            continue
        email = email.lower()
        role_name = values["Role"].strip()
        if not role_name:
            entry["reason"] = CHOOSE_ROLE
            continue
        role = by_name.get(role_name.casefold())
        if role is None:
            entry["reason"] = NO_ROLE.format(name=role_name)
            continue
        extension = values["Extension"].strip()
        if extension and validators.extension(extension) is None:
            entry["reason"] = BAD_EXTENSION
            continue
        departments, problem = _departments(values["Departments"], tenant)
        if problem:
            entry["reason"] = problem
            continue
        membership = existing.get(email)
        name = values["Name"].strip()
        if membership is None:
            try:
                name = _NAME.validate_python(name)
            except ValidationError:
                entry["reason"] = BAD_NAME
                continue
        if email in seen:
            entry["reason"] = TWICE
            continue
        seen.add(email)
        role_spec = roles.spec(role)
        if membership is None:
            account = db.scalar(select(User).where(func.lower(User.email) == email))
            if account is not None and account.is_super_admin:
                entry["reason"] = memberships.OPERATOR_EMAIL
                continue
            if not can_grant(scope.role, scope.caps, role_spec):
                entry["reason"] = memberships.CANNOT_GRANT
                continue
            try:
                entry["invite"] = MemberInvite(email=email, full_name=name, role_id=role.id,
                                               extension=extension or None, departments=departments, invite=True)
            except ValidationError:  # checked above already; never a 500 for one row
                entry["reason"] = BAD_EMAIL
                continue
            new_rows += 1
            if new_rows > MAX_NEW:
                entry["reason"] = TOO_MANY_NEW
                entry["over_limit"] = True
                continue
            entry["status"] = "new"
            continue
        current = roles.role_of(db, membership)
        target = normalise_access(role_spec, Access(True, True, None if departments is None else
                                                    frozenset(departments), frozenset()))
        changes: dict = {}
        if role.id != current.id:
            changes["role_id"] = role.id
        if extension and extension != membership.extension:
            changes["extension"] = extension
        wanted = None if target.departments is None else sorted(target.departments)
        if wanted != membership.departments:
            changes["departments"] = wanted
        if name and name != membership.user.full_name:
            entry["reason"] = NAME_BY_PERSON
        if not changes:
            entry["status"] = "same"
            continue
        if membership.user_id == scope.user.id:  # only a change to your own access is refused
            entry["reason"] = SELF
            continue
        if not may_change:
            entry["reason"] = NO_CHANGE_RIGHT
            continue
        if not scope.is_operator and not can_manage(scope.role, scope.caps, roles.spec(current)):
            entry["reason"] = memberships.CANNOT_MANAGE
            continue
        if "role_id" in changes and not can_grant(scope.role, scope.caps, role_spec):
            entry["reason"] = memberships.CANNOT_GRANT
            continue
        if "role_id" in changes and _is_active_owner(db, membership) and not role_spec.is_owner:
            if owners_left <= 1:
                entry["reason"] = memberships.LAST_OWNER
                continue
            owners_left -= 1
        entry["status"] = "update"
        entry["membership"] = membership
        entry["update"] = MemberUpdate(**changes)
    return out


def preview(db: Session, scope: OrgScope, rows) -> dict:
    entries = _classify(db, scope, rows)
    counts = {s: sum(1 for e in entries if e["status"] == s) for s in ("new", "update", "same", "error")}
    return {
        "rows": [{"line": e["line"], "status": e["status"], "reason": e["reason"], "values": e["values"]}
                 for e in entries],
        "counts": counts,
        "over_limit": sum(1 for e in entries if e.get("over_limit")),
    }


def apply(db: Session, scope: OrgScope, background: BackgroundTasks, rows, mode: Literal["add", "add_update"],
          file_name: str, request) -> dict:
    entries = _classify(db, scope, rows)
    tenant_id = scope.tenant_id
    added = updated = skipped = 0
    errors = []
    no_invites: str | None = None

    def refuse(entry: dict, reason: str) -> None:
        nonlocal skipped
        skipped += 1
        errors.append({"line": entry["line"], "reason": reason})

    for e in entries:
        if e["status"] == "error":
            refuse(e, e["reason"])
        elif e["status"] == "update" and mode == "add":
            skipped += 1
        elif e["status"] == "new" and no_invites:
            refuse(e, no_invites)
        elif e["status"] in ("new", "update"):
            try:
                if e["status"] == "new":
                    memberships.add_member(db, scope, background, e["invite"], request)
                    added += 1
                else:
                    memberships.update_member(db, scope, e["membership"], e["update"], request)
                    updated += 1
            except HTTPException as exc:
                db.rollback()  # the refused row only: earlier rows are already committed
                if e["status"] == "new" and exc.status_code == 503:
                    no_invites = exc.detail
                refuse(e, exc.detail)
            except Exception:  # one row must not lose the rows before it, or the audit of the whole file
                db.rollback()
                logger.exception("Member import: line %s couldn't be saved", e["line"])
                refuse(e, NOT_SAVED)
    audit_service.record_in(db, scope, "import.members", request=request, target_type="tenant", target_id=tenant_id,
                            details={"file": file_name, "mode": mode, "added": added, "updated": updated,
                                     "skipped": skipped})
    db.commit()
    return {"added": added, "updated": updated, "skipped": skipped, "errors": errors}


def current_rows(db: Session, tenant_id: int) -> list[list[str]]:
    """This organisation's members, in any state, never an operator. Departments ";"-joined; blank: every one."""
    rows = db.scalars(select(Membership).join(User, User.id == Membership.user_id)
                      .where(Membership.tenant_id == tenant_id, User.role != UserRole.super_admin)
                      .options(selectinload(Membership.user))
                      .order_by(User.full_name, User.email))
    return [[m.user.full_name, m.user.email, roles.role_of(db, m).name, m.extension or "",
             ";".join(m.departments or [])] for m in rows]
