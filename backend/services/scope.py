"""Which organisation a request is for, and what the person may do there.

resolve_scope answers from the database on every request: the token says who, never which organisation or what role.
A member naming an organisation they can't use gets 404, the same as one that doesn't exist, so ids can't be probed.
"""
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from backend.models import Membership, Tenant, User
from backend.permissions import Cap, RoleSpec, effective_caps
from backend.services import local_time, roles

ORG_NOT_FOUND = "Organisation not found"
CHOOSE_ORGANISATION = "Choose an organisation"
NO_ORGANISATION = "You aren't part of an organisation"
APPOINTMENTS_OFF = "Appointments isn't turned on for this organisation."
APPOINTMENT_CAPS = frozenset({Cap.APPOINTMENTS_VIEW, Cap.APPOINTMENTS_MANAGE})


@dataclass(frozen=True)
class OrgScope:
    user: User
    tenant: Tenant | None  # None: an operator's view across every organisation
    role: RoleSpec | None  # None for operators
    caps: frozenset[Cap]
    departments: frozenset[str] | None  # None: every department
    membership_id: int | None

    @property
    def tenant_id(self) -> int | None:
        return None if self.tenant is None else self.tenant.id

    @property
    def is_operator(self) -> bool:
        return self.role is None

    @property
    def actor_role(self) -> str:
        return "super_admin" if self.role is None else self.role.label[:80]

    @property
    def zone(self) -> ZoneInfo:
        """The calendar this request reads in: the organisation's own, whoever is looking. Across every organisation
        an operator reads in their own zone (My account), else UTC."""
        if self.tenant is None:
            return local_time.zone(self.user.time_zone or "UTC")
        return local_time.zone(self.tenant.time_zone or "UTC")

    def can(self, cap: Cap) -> bool:
        return cap in self.caps

    def require(self, cap: Cap) -> None:
        if cap in APPOINTMENT_CAPS and self.tenant is not None and not self.tenant.appointments_enabled:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=APPOINTMENTS_OFF)  # even for operators
        if cap not in self.caps:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")


def usable_memberships(db: Session, user: User) -> list[Membership]:
    """Memberships that are switched on and accepted, in an organisation that is on, on an account that is on.
    By organisation name. Operators have none."""
    if user.is_super_admin or not user.is_active:
        return []
    return list(db.scalars(
        select(Membership).join(Tenant, Tenant.id == Membership.tenant_id)
        .where(Membership.user_id == user.id, Membership.is_active.is_(True), Membership.accepted_at.is_not(None),
               Tenant.is_active.is_(True))
        .options(joinedload(Membership.tenant)).order_by(Tenant.name, Membership.id)))


def has_usable_membership(db: Session, user: User) -> bool:
    return bool(usable_memberships(db, user))


def _org_gate(db: Session, membership: Membership) -> None:
    """A later project's per-organisation rules go here (for example "this organisation requires two-step sign-in").
    Does nothing yet; called for every member scope."""


def _operator_scope(user: User, tenant: Tenant | None) -> OrgScope:
    return OrgScope(user=user, tenant=tenant, role=None, caps=frozenset(Cap), departments=None, membership_id=None)


def _member_scope(db: Session, user: User, membership: Membership) -> OrgScope:
    """What they may do is their role row's, read now: a change to the role applies on their next request.
    The caps stay whole when Appointments is off: they are the actor's side of every grant rule, and require() refuses
    the two appointment caps itself. Only what /auth/me reports drops them."""
    access, role = membership.access, roles.spec_of(db, membership)
    caps = effective_caps(role, access)
    return OrgScope(
        user=user, tenant=membership.tenant, role=role, caps=caps,
        departments=None if role.full_access else access.departments, membership_id=membership.id)


def resolve_scope(db: Session, user: User, requested_tenant_id: int | None, *, allow_platform: bool = False) -> OrgScope:
    if user.is_super_admin:
        if requested_tenant_id is None:
            if allow_platform:
                return _operator_scope(user, None)
            raise HTTPException(status_code=422, detail=CHOOSE_ORGANISATION)
        tenant = db.get(Tenant, requested_tenant_id)
        if tenant is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ORG_NOT_FOUND)
        return _operator_scope(user, tenant)

    usable = usable_memberships(db, user)
    if requested_tenant_id is not None:
        chosen = next((m for m in usable if m.tenant_id == requested_tenant_id), None)
        if chosen is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ORG_NOT_FOUND)
    elif len(usable) == 1:
        chosen = usable[0]
    elif usable:
        raise HTTPException(status_code=422, detail=CHOOSE_ORGANISATION)
    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NO_ORGANISATION)
    _org_gate(db, chosen)
    return _member_scope(db, user, chosen)


def me_scope(db: Session, user: User, requested_tenant_id: int | None) -> OrgScope | None:
    """For /auth/me only, and it never raises. A member gets the organisation they asked for if they can use it,
    otherwise the first they can by name. An operator gets one only when they name an organisation that exists."""
    if user.is_super_admin:
        tenant = None if requested_tenant_id is None else db.get(Tenant, requested_tenant_id)
        return None if tenant is None else _operator_scope(user, tenant)
    usable = usable_memberships(db, user)
    if not usable:
        return None
    chosen = next((m for m in usable if m.tenant_id == requested_tenant_id), usable[0])
    return _member_scope(db, user, chosen)
