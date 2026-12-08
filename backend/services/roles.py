"""Roles as data (issue #17): the built-ins, each organisation's own, and the rules for changing them.

Built-ins live once, with no organisation, and are seeded at start-up (ensure_builtins); a test database gets them
the first time one is asked for. Their capabilities always come from permissions.BUILTIN_ROLES, so a new capability
reaches Owners and Admins without touching the database. An organisation's own roles keep theirs in `caps`.

The rules, all on the server:
- built-ins can't be changed or deleted, only duplicated;
- nobody makes, changes, deletes or gives a role with a capability they don't hold (permissions.can_grant);
- a role someone has can't be deleted;
- what changes applies at once: resolve_scope reads the role on every request.
"""
from fastapi import HTTPException, Request, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import MemberRole, Membership, Role
from backend.permissions import (
    BUILTIN_ROLES,
    CAP_INFO,
    Cap,
    RoleSpec,
    can_grant,
    effective_caps,
    parse_caps,
    with_implied,
)
from backend.services import audit_service

ROLE_NOT_FOUND = "Role not found"
BUILTIN_READ_ONLY = "Built-in roles can't be changed. Duplicate it to make your own."
NAME_TAKEN = "There's already a role called {name}."
IN_USE = "Move its {count} {people} to another role first."
CANNOT_GIVE_CAPS = "You can't give a permission you don't have yourself: {names}."
CANNOT_TOUCH = "This role has permissions you don't have, so you can't change it."


# ------------------------------------------------------------------ built-ins


def ensure_builtins(db: Session) -> dict[str, Role]:
    """The built-in rows, made when missing and kept in step with permissions.BUILTIN_ROLES. Idempotent."""
    rows = {r.key: r for r in db.scalars(select(Role).where(Role.key.is_not(None)))}
    changed = False
    for key, builtin in BUILTIN_ROLES.items():
        caps = sorted(c.value for c in builtin.caps)
        row = rows.get(key)
        if row is None:
            row = Role(key=key, tenant_id=None, name=builtin.name, description=builtin.description, caps=caps,
                       is_builtin=True)
            db.add(row)
            rows[key] = row
            changed = True
        elif (row.name, row.description, row.caps, row.is_builtin) != (builtin.name, builtin.description, caps, True):
            row.name, row.description, row.caps, row.is_builtin = builtin.name, builtin.description, caps, True
            changed = True
    if changed:
        db.flush()
    return rows


def builtin(db: Session, key: str) -> Role:
    row = db.scalar(select(Role).where(Role.key == key))
    return row if row is not None else ensure_builtins(db)[key]


def backfill(db: Session) -> None:
    """At start-up: the built-ins are there, and every membership points at its role row (from the old role name).
    Idempotent, so it needs no flag: a membership that has a role_id is never touched."""
    rows = ensure_builtins(db)
    for membership in db.scalars(select(Membership).where(Membership.role_id.is_(None))):
        assign(membership, rows[membership.role.value])
    db.commit()


# ------------------------------------------------------------------ reading a role


def spec(role: Role) -> RoleSpec:
    builtin_role = BUILTIN_ROLES.get(role.key or "") if role.is_builtin else None
    caps = builtin_role.caps if builtin_role else with_implied(parse_caps(role.caps))
    return RoleSpec(id=role.id, key=role.key if role.is_builtin else None, name=role.name, caps=caps)


def role_of(db: Session, membership: Membership) -> Role:
    """A membership's role row: the one it points at, or (one made before roles were rows) its built-in."""
    if membership.role_ref is not None:
        return membership.role_ref
    return builtin(db, membership.role.value)


def spec_of(db: Session, membership: Membership) -> RoleSpec:
    return spec(role_of(db, membership))


def member_caps(db: Session, membership: Membership) -> frozenset[Cap]:
    return effective_caps(spec_of(db, membership), membership.access)


def mirror(role: Role) -> MemberRole:
    """What memberships.role says for this role, for readers that haven't moved to role rows."""
    builtin_role = BUILTIN_ROLES.get(role.key or "") if role.is_builtin else None
    return builtin_role.mirror if builtin_role else MemberRole.staff


def assign(membership: Membership, role: Role) -> None:
    membership.role_ref = role
    membership.role_id = role.id
    membership.role = mirror(role)


def public_key(role: Role) -> str:
    """The role as the API names it: a built-in's key, or "custom"."""
    return role.key if role.is_builtin and role.key else "custom"


def visible(db: Session, tenant_id: int) -> list[Role]:
    """The roles an organisation can use: the built-ins, highest first, then its own by name."""
    order = list(BUILTIN_ROLES)
    builtins = sorted(ensure_builtins(db).values(), key=lambda r: order.index(r.key))
    own = db.scalars(select(Role).where(Role.tenant_id == tenant_id).order_by(func.lower(Role.name)))
    return [*builtins, *own]


def find(db: Session, tenant_id: int, role_id: int) -> Role:
    """A role this organisation can use: a built-in or its own. Another organisation's answers 404, as missing."""
    role = db.get(Role, role_id)
    if role is None or not (role.is_builtin or role.tenant_id == tenant_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, ROLE_NOT_FOUND)
    return role


def by_key_or_id(db: Session, tenant_id: int, *, role_id: int | None, key: str | None) -> Role:
    if role_id is not None:
        return find(db, tenant_id, role_id)
    if key is not None and key in BUILTIN_ROLES:
        return builtin(db, key)
    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a role")


def counts(db: Session, tenant_id: int) -> dict[int, int]:
    """People with each role in this organisation, invites included."""
    rows = db.execute(select(Membership.role_id, func.count(Membership.id))
                      .where(Membership.tenant_id == tenant_id, Membership.role_id.is_not(None))
                      .group_by(Membership.role_id))
    return dict(rows.all())


# ------------------------------------------------------------------ changing roles (routers/roles.py)


def _caps_named(values: list[str]) -> frozenset[Cap]:
    unknown = [v for v in values if v not in {c.value for c in Cap}]
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"There's no permission called {unknown[0]}.")
    return with_implied(Cap(v) for v in values)


def _check_grantable(scope, caps: frozenset[Cap]) -> None:
    if scope.is_operator:
        return
    missing = caps - scope.caps
    if missing:
        names = ", ".join(CAP_INFO[c].label for c in sorted(missing, key=list(CAP_INFO).index))
        raise HTTPException(status.HTTP_403_FORBIDDEN, CANNOT_GIVE_CAPS.format(names=names))


def _check_editable(scope, role: Role) -> None:
    if role.is_builtin:
        raise HTTPException(status.HTTP_409_CONFLICT, BUILTIN_READ_ONLY)
    if not can_grant(scope.role, scope.caps, spec(role)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, CANNOT_TOUCH)


def _check_name(db: Session, tenant_id: int, name: str, *, except_id: int | None = None) -> None:
    lowered = name.casefold()
    taken = any(r.name.casefold() == lowered and r.id != except_id for r in visible(db, tenant_id))
    if taken:
        raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN.format(name=name))


def _sorted(caps: frozenset[Cap]) -> list[str]:
    return sorted(c.value for c in caps)


def _audit(db: Session, scope, action: str, role: Role, request: Request | None, **details) -> None:
    audit_service.record_in(db, scope, action, request=request, target_type="role", target_id=role.id,
                            details={"name": role.name, **details})


def create(db: Session, scope, *, name: str, description: str, caps: list[str],
           request: Request | None = None) -> Role:
    wanted = _caps_named(caps)
    _check_grantable(scope, wanted)
    _check_name(db, scope.tenant_id, name)
    role = Role(tenant_id=scope.tenant_id, key=None, name=name, description=description, caps=_sorted(wanted),
                is_builtin=False, created_by_id=scope.user.id, updated_at=utcnow())
    db.add(role)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN.format(name=name)) from None
    _audit(db, scope, "role.created", role, request, caps={"before": [], "after": role.caps})
    db.commit()
    db.refresh(role)
    return role


def update(db: Session, scope, role: Role, changes: dict, request: Request | None = None) -> Role:
    _check_editable(scope, role)
    before = {"name": role.name, "description": role.description, "caps": list(role.caps)}
    if changes.get("caps") is not None:
        wanted = _caps_named(changes["caps"])
        _check_grantable(scope, wanted)
        role.caps = _sorted(wanted)
    if changes.get("name") is not None and changes["name"] != role.name:
        _check_name(db, scope.tenant_id, changes["name"], except_id=role.id)
        role.name = changes["name"]
    if changes.get("description") is not None:
        role.description = changes["description"]
    after = {"name": role.name, "description": role.description, "caps": list(role.caps)}
    if before != after:
        role.updated_at = utcnow()
        details = {"caps": {"before": before["caps"], "after": after["caps"]}}
        if before["name"] != after["name"]:
            details["renamed"] = [before["name"], after["name"]]
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN.format(name=after["name"])) from None
        _audit(db, scope, "role.updated", role, request, **details)
    db.commit()
    db.refresh(role)
    return role


def delete(db: Session, scope, role: Role, request: Request | None = None) -> None:
    _check_editable(scope, role)
    in_use = db.scalar(select(func.count(Membership.id)).where(Membership.role_id == role.id))
    if in_use:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            IN_USE.format(count=in_use, people="person" if in_use == 1 else "people"))
    _audit(db, scope, "role.deleted", role, request, caps={"before": list(role.caps), "after": []})
    db.delete(role)
    db.commit()


def duplicate(db: Session, scope, source: Role, request: Request | None = None) -> Role:
    """A copy of any role this organisation can use, as its own, named "<name> (copy)" (then 2, 3…). Only the
    capabilities the person holds come across: they can't give the rest."""
    caps = spec(source).caps if scope.is_operator else spec(source).caps & scope.caps
    taken = {r.name.casefold() for r in visible(db, scope.tenant_id)}
    name, n = f"{source.name} (copy)"[:60], 2
    while name.casefold() in taken:
        name, n = f"{source.name} (copy {n})"[:60], n + 1
    return create(db, scope, name=name, description=source.description, caps=_sorted(caps), request=request)


def key_is(*keys: str):
    """A where-clause: the membership's role is one of these built-ins. Needs Role outer-joined on role_id. A
    membership made before roles were rows goes by its old role name."""
    return or_(Role.key.in_(keys), and_(Membership.role_id.is_(None), Membership.role.in_(keys)))
