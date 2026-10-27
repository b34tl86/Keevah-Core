"""Memberships: the last-Owner guard, and keeping the old one-organisation accounts in step with their membership.

Every organisation keeps at least one active Owner. No change takes it from one to none (owner_guard). An
organisation that never had one (new, or one the migration found no Owner for) may stay without.

Until the members API arrives, people are still added and changed through the old /api/users routes, invites and
password resets, which write the account (role, invite). Each of those writes also writes the person's one
membership, in the same transaction (mirror_legacy_user), because the membership is what sign-in and access read.
Switching someone on or off is the membership's alone: the old routes write it there and never on the account, so
whatever switched them off, the Members page can switch them on again.
"""
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import MemberRole, Membership, Tenant, User, UserRole

LAST_OWNER = "Every organisation needs an owner. Make someone else an owner first."

# Owners and Admins always have every switch on; Staff start with transcripts and without export.
_FULL_ACCESS = {"can_read_transcripts": True, "can_export": True, "departments": None}
_STAFF_ACCESS = {"can_read_transcripts": True, "can_export": False, "departments": None}


def active_owner_count(db: Session, tenant_id: int) -> int:
    """Owner memberships that are switched on and accepted, on accounts that are on. Whether the organisation itself
    is on doesn't matter: switching it off and on again mustn't leave it without an Owner."""
    return db.scalar(
        select(func.count(Membership.id)).join(User, User.id == Membership.user_id)
        .where(Membership.tenant_id == tenant_id, Membership.role == MemberRole.owner,
               Membership.is_active.is_(True), Membership.accepted_at.is_not(None), User.is_active.is_(True)))


def tenants_with_an_active_owner(db: Session) -> set[int]:
    """The organisations active_owner_count finds at least one Owner in, in one query."""
    return set(db.scalars(
        select(Membership.tenant_id).join(User, User.id == Membership.user_id)
        .where(Membership.role == MemberRole.owner, Membership.is_active.is_(True),
               Membership.accepted_at.is_not(None), User.is_active.is_(True)).distinct()))


@contextmanager
def owner_guard(db: Session, tenant_id: int) -> Iterator[None]:
    """Refuse (409 LAST_OWNER) a change made inside the block that leaves the organisation with no active Owner when
    it had one. Enter it before the change is written. The second count runs after the flush, while this
    transaction holds the database's write lock, so two Owners demoting each other at once can't both get through.
    On a refusal the caller's session holds the flushed change: roll it back (closing a request's session does)."""
    before = active_owner_count(db, tenant_id)
    yield
    db.flush()
    after = active_owner_count(db, tenant_id)
    if before > 0 and after == 0:
        raise HTTPException(status.HTTP_409_CONFLICT, LAST_OWNER)


def legacy_member_role(db: Session, tenant_id: int, role: UserRole) -> MemberRole:
    """The membership role an old-style role maps to: a viewer is Staff; an admin is Admin, or the Owner where the
    organisation has no active Owner."""
    if role == UserRole.viewer:
        return MemberRole.staff
    if role == UserRole.admin:
        return MemberRole.owner if active_owner_count(db, tenant_id) == 0 else MemberRole.admin
    raise ValueError(f"{role.value} has no membership role")


def legacy_membership(user: User) -> Membership | None:
    """The membership in the organisation an old-style account names (user.tenant_id); None for operators. Through
    the relationship, which holds one made earlier in this transaction and not yet flushed. For Tasks 2 to 6b only."""
    if user.tenant_id is None:
        return None
    return next((m for m in user.memberships if m.tenant_id == user.tenant_id), None)


def mirror_legacy_user(db: Session, user: User) -> Membership | None:
    """Copy an old-style account (role admin or viewer, one organisation in user.tenant_id) onto its membership there,
    creating the membership if it's missing. Call it after the account's change, before the commit (inside
    owner_guard where the change could remove an Owner). Returns None, writing nothing, for operators and for
    member accounts, whose memberships aren't described by the account. For Tasks 2 to 6b only.

    - role: a viewer is Staff, with transcripts on, export off and every department. An admin keeps an existing
      Owner membership, or else takes legacy_member_role (so an admin made or edited where the organisation has no
      active Owner becomes its Owner). Owners and Admins always have every switch on.
    - is_active: never copied. A membership made here starts as the account is; after that, on or off is the
      membership's own, written by whoever switches it.
    - the invite: invite_sent_at and invite_failed copied; accepted once the account is no longer invited.
    """
    if user.role not in (UserRole.admin, UserRole.viewer) or user.tenant_id is None:
        return None
    # Never a flush here: the caller decides when its change meets the database (and handles what that raises).
    membership = legacy_membership(user)
    if user.role == UserRole.viewer:
        role, access = MemberRole.staff, _STAFF_ACCESS
    elif membership is not None and membership.role == MemberRole.owner:
        role, access = MemberRole.owner, _FULL_ACCESS
    else:
        role, access = legacy_member_role(db, user.tenant_id, UserRole.admin), _FULL_ACCESS
    changes = {"role": role, **access, "invite_sent_at": user.invite_sent_at, "invite_failed": user.invite_failed}
    if user.invite_status is None and (membership is None or membership.accepted_at is None):
        changes["accepted_at"] = utcnow()
    if membership is None:
        membership = Membership(tenant_id=user.tenant_id, is_active=user.is_active, **changes)
        user.memberships.append(membership)
        return membership
    changed = {field: value for field, value in changes.items() if getattr(membership, field) != value}
    for field, value in changed.items():
        setattr(membership, field, value)
    if changed:
        membership.updated_at = utcnow()
    return membership


@contextmanager
def legacy_write(db: Session, user: User) -> Iterator[None]:
    """Change an old-style account inside the block: the change and its mirror onto the membership run under the
    last-Owner guard of the account's organisation, ready for the caller's commit. Enter it before writing anything.
    An operator has no organisation, so nothing is guarded or mirrored. For Tasks 2 to 6b only."""
    if user.tenant_id is None:
        yield
        return
    with owner_guard(db, user.tenant_id):
        yield
        mirror_legacy_user(db, user)


def pending_memberships(db: Session, user: User) -> list[Membership]:
    """Invites not yet accepted that could still be: the membership, its organisation and the account are all on.
    Operators have none."""
    if user.is_super_admin or not user.is_active:
        return []
    return list(db.scalars(
        select(Membership).join(Tenant, Tenant.id == Membership.tenant_id)
        .where(Membership.user_id == user.id, Membership.accepted_at.is_(None), Membership.is_active.is_(True),
               Tenant.is_active.is_(True))
        .order_by(Membership.id)))


def pending_membership(db: Session, user: User, target: str | None) -> Membership | None:
    """The not-yet-accepted membership an invite link was issued for (its target: the organisation's id), while it,
    its organisation and the account are on. None for anything else, which the link answers as a dead one."""
    if target is None or not target.isdecimal():
        return None
    tenant_id = int(target)
    return next((m for m in pending_memberships(db, user) if m.tenant_id == tenant_id), None)
