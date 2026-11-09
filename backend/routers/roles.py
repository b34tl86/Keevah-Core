"""Roles & permissions (issue #17): the capability list, and an organisation's roles.

The organisation is the query's (?tenant_id=, which operators must name). Reading the roles needs members.view,
members.invite or roles.manage: the Members page offers them on invite and on a person's page. Changing them needs
roles.manage, and the rules in services/roles.py: built-ins are read only, nobody gives a capability they don't hold,
and a role in use can't be deleted.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from backend.dependencies import get_current_user, get_db, org_scope
from backend.models import Role, User
from backend.permissions import CAP_GROUPS, CAP_INFO, Cap, can_grant, default_access
from backend.schemas.role import (
    PermissionGroupOut,
    PermissionOut,
    RoleCreate,
    RoleDefaults,
    RoleOut,
    RoleUpdate,
)
from backend.services import roles
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api", tags=["roles"])

MANAGE = org_scope(Cap.ROLES_MANAGE)
READERS = (Cap.MEMBERS_VIEW, Cap.MEMBERS_INVITE, Cap.ROLES_MANAGE)


def _reader(scope: OrgScope = Depends(org_scope())) -> OrgScope:
    if not any(scope.can(cap) for cap in READERS):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
    return scope


def role_out(scope: OrgScope, role: Role, count: int) -> RoleOut:
    spec = roles.spec(role)
    defaults = default_access(spec)
    assignable = can_grant(scope.role, scope.caps, spec)
    return RoleOut(
        id=role.id, key=spec.key, name=role.name, description=role.description or "",
        caps=sorted(c.value for c in spec.caps), is_builtin=role.is_builtin, full_access=spec.full_access,
        member_count=count,
        defaults=RoleDefaults(can_read_transcripts=defaults.can_read_transcripts, can_export=defaults.can_export),
        can_assign=assignable, can_edit=assignable and not role.is_builtin and scope.can(Cap.ROLES_MANAGE))


def _one(db: Session, scope: OrgScope, role: Role) -> RoleOut:
    return role_out(scope, role, roles.counts(db, scope.tenant_id).get(role.id, 0))


@router.get("/permissions", response_model=list[PermissionGroupOut])
def list_permissions(_user: User = Depends(get_current_user)):
    """Every capability a role can hold, grouped, each with what it allows. The same for everyone; platform work
    isn't in it."""
    return [PermissionGroupOut(label=group, permissions=[
        PermissionOut(key=cap.value, label=info.label, explanation=info.explanation)
        for cap, info in CAP_INFO.items() if info.group == group]) for group in CAP_GROUPS]


@router.get("/roles", response_model=list[RoleOut])
def list_roles(db: Session = Depends(get_db), scope: OrgScope = Depends(_reader)):
    """The built-ins, highest first, then the organisation's own by name, each with how many people have it."""
    counts = roles.counts(db, scope.tenant_id)
    return [role_out(scope, r, counts.get(r.id, 0)) for r in roles.visible(db, scope.tenant_id)]


@router.post("/roles", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
def create_role(body: RoleCreate, request: Request, db: Session = Depends(get_db),
                scope: OrgScope = Depends(MANAGE)):
    role = roles.create(db, scope, name=body.name, description=body.description, caps=body.caps, request=request)
    return _one(db, scope, role)


@router.patch("/roles/{role_id}", response_model=RoleOut)
def update_role(role_id: int, body: RoleUpdate, request: Request, db: Session = Depends(get_db),
                scope: OrgScope = Depends(MANAGE)):
    role = roles.find(db, scope.tenant_id, role_id)
    role = roles.update(db, scope, role, body.model_dump(exclude_unset=True), request)
    return _one(db, scope, role)


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(role_id: int, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    roles.delete(db, scope, roles.find(db, scope.tenant_id, role_id), request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/roles/{role_id}/duplicate", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
def duplicate_role(role_id: int, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    role = roles.duplicate(db, scope, roles.find(db, scope.tenant_id, role_id), request)
    return _one(db, scope, role)
