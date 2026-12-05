"""Memberships: people in organisations. The last-Owner guard, invites, and the members API's rules.

Every organisation keeps at least one active Owner. No change takes it from one to none (owner_guard). An
organisation that never had one (new, or one the migration found no Owner for) may stay without.

The invite is the pending membership: it carries the role and switches chosen when it was sent, and its link names
the organisation, so a person can hold one live link per organisation. What a role may do is permissions.py's; who may
give or change which role is the grant table there (can_grant, can_manage), and these functions apply it.
"""
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from fastapi import BackgroundTasks, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import MemberRole, Membership, Role, Tenant, User, UserRole
from backend.permissions import (
    CAP_INFO,
    PERSON_GRANTABLE,
    Access,
    Cap,
    RoleSpec,
    can_grant,
    can_manage,
    default_access,
    effective_caps,
    normalise_access,
)
from backend.schemas.member import MemberInvite, MemberOut, MemberUpdate
from backend.services import audit_service, roles, session_service, verification_codes
from backend.services.auth_service import hash_password
from backend.services.errors import field_error
from backend.services.security_policy import require_strong_password
from backend.services.verification_codes import INVITE, CodeError, Cooldown

if TYPE_CHECKING:
    from backend.services.scope import OrgScope

LAST_OWNER = "Every organisation needs an owner. Make someone else an owner first."



def _is_owner():
    return roles.key_is(MemberRole.owner.value)


def active_owner_count(db: Session, tenant_id: int) -> int:
    """Owner memberships that are switched on and accepted, on accounts that are on. Whether the organisation itself
    is on doesn't matter: switching it off and on again mustn't leave it without an Owner."""
    return db.scalar(
        select(func.count(Membership.id)).join(User, User.id == Membership.user_id)
        .outerjoin(Role, Role.id == Membership.role_id)
        .where(Membership.tenant_id == tenant_id, _is_owner(),
               Membership.is_active.is_(True), Membership.accepted_at.is_not(None), User.is_active.is_(True)))


def tenants_with_an_active_owner(db: Session) -> set[int]:
    """The organisations active_owner_count finds at least one Owner in, in one query."""
    return set(db.scalars(
        select(Membership.tenant_id).join(User, User.id == Membership.user_id)
        .outerjoin(Role, Role.id == Membership.role_id)
        .where(_is_owner(), Membership.is_active.is_(True),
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


# ------------------------------------------------------------------ invites

PASSWORD_NOT_NEEDED = "You already have a password. Leave this blank to join."


def withdraw_invites(db: Session, user: User) -> None:
    """Every invite link the person holds stops working, and their pending memberships show the invite as failed,
    ready to be sent again: their address changed (the links went to the old one), or their login was switched off
    (switched on again within the links' 72 hours, an old one mustn't come back). The caller commits."""
    verification_codes.discard(db, user, INVITE)
    now = utcnow()
    for m in db.scalars(select(Membership).where(Membership.user_id == user.id, Membership.accepted_at.is_(None))):
        if m.invite_sent_at is not None or m.invite_failed:
            m.invite_failed, m.updated_at = True, now


def accept_invite(db: Session, token: str, password: str | None, request: Request) -> Membership | None:
    """Join the organisation an invite link names (design: Invites, Accept). Never reads the request's session: an
    invite opened where someone else is signed in joins the invited account only.

    - A dead link, a membership that isn't waiting, or an account, membership or organisation that's off: 400.
    - A new account (needs_password) needs a strong password: 422 on `password`. It is set, needs_password is
      cleared and every session revoked, as a password reset does.
    - An account that already has a password must leave it out: 422 PASSWORD_NOT_NEEDED, and the link stays live.
    - The link is spent first, in one statement, so of two accepts at the same moment one wins. Then the membership
      is accepted, its invite fields cleared, and user.invite_accepted audited in its organisation.

    Returns the membership; None for an operator's link from before memberships (it names no organisation)."""
    from backend.routers.invites import LINK_DEAD

    try:
        user, row = verification_codes.verify_link(db, token, INVITE)
    except CodeError:
        db.commit()  # an expired link's row is deleted for good
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_DEAD) from None
    operator = user.is_super_admin and row.target is None
    membership = None if operator else pending_membership(db, user, row.target)
    if (membership is None and not operator) or not user.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_DEAD)
    hashed = None
    if user.needs_password or operator:
        if not password:
            raise field_error("password", "Choose a password to join.", status.HTTP_422_UNPROCESSABLE_CONTENT)
        require_strong_password(db, password, "password")
        hashed = hash_password(password)  # slow: done before the spend, which takes the database's write lock
    elif password is not None:
        raise field_error("password", PASSWORD_NOT_NEEDED, status.HTTP_422_UNPROCESSABLE_CONTENT)
    # Spent first, in one statement: of two requests that found the link live at the same moment, one wins.
    if not verification_codes.spend(db, row):
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, LINK_DEAD)
    if hashed is not None:
        user.hashed_password, user.needs_password = hashed, False
        session_service.revoke_all_sessions(db, user)
    if membership is not None:
        now = utcnow()
        membership.accepted_at, membership.invite_sent_at, membership.invite_failed = now, None, False
        membership.updated_at = now
    audit_service.record(db, "user.invite_accepted", tenant_id=membership.tenant_id if membership else None,
                         actor=user, actor_role=roles.spec_of(db, membership).label if membership else "super_admin",
                         request=request, target_type="user", target_id=user.id, details={"email": user.email})
    db.commit()
    return membership


# ------------------------------------------------------------------ the members API (routers/members.py)

CANNOT_GRANT = "You can't give someone a role above your own."
CANNOT_MANAGE = "You can't change people with this role."
SELF_CHANGE = "You can't change your own role, access or status."
EXISTING_ACCOUNT = "This person already has a Keevah account. Send an invite instead."
ALREADY_MEMBER = "This person is already a member."
ALREADY_INVITED = "Already invited; resend instead"
ALREADY_JOINED = "This person has already joined."
OPERATOR_EMAIL = "This address belongs to a Keevah operator."
UNKNOWN_DEPARTMENT = "There's no department called {name}."
STEWARDS_ONLY = "This person also uses Keevah elsewhere, so only they can change their sign-in details."
MEMBER_NOT_FOUND = "Member not found"
PASSWORD_OR_INVITE = "Enter a password, or send an invite instead"
NOT_GRANTABLE = "Only these can be given to one person: {names}."
EXTRA_NOT_HELD = "You can't give or take away {labels}: you don't have it yourself."
EXTRAS_NEED_CHANGE_ROLE = "Only people who can change access can give extra access when inviting."


def find_member(db: Session, tenant_id: int, user_id: int) -> Membership:
    """This person's membership of this organisation, in any state. 404 otherwise."""
    membership = db.scalar(select(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == user_id))
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, MEMBER_NOT_FOUND)
    return membership


def _shared(db: Session, user_id: int, tenant_id: int) -> bool:
    """Whether the account has a membership, in any state, of another organisation."""
    return bool(db.scalar(select(func.count(Membership.id)).where(
        Membership.user_id == user_id, Membership.tenant_id != tenant_id)))


def _may_manage(scope: "OrgScope", db: Session, membership: Membership, cap: Cap = Cap.MEMBERS_CHANGE_ROLE) -> bool:
    """The grant table: someone else, whose role the actor could give (operators: anyone), holding `cap`."""
    if membership.user_id == scope.user.id:
        return False
    if scope.is_operator:
        return True
    return scope.can(cap) and can_manage(scope.role, scope.caps, roles.spec_of(db, membership))


def account_steward(db: Session, scope: "OrgScope", target: User) -> bool:
    """Who may change someone's sign-in details (email, password, two-step) from an organisation: an operator, or
    someone with members.change_role who could give the person's role, about someone else who is no operator and
    belongs to no other organisation, in any state. Otherwise only the person, from My account."""
    if scope.is_operator:
        return True
    if target.id == scope.user.id or target.is_super_admin or not scope.can(Cap.MEMBERS_CHANGE_ROLE):
        return False
    membership = db.scalar(select(Membership).where(Membership.tenant_id == scope.tenant_id,
                                                    Membership.user_id == target.id))
    if membership is None or not can_manage(scope.role, scope.caps, roles.spec_of(db, membership)):
        return False
    return not _shared(db, target.id, scope.tenant_id)


def member_out(db: Session, scope: "OrgScope", membership: Membership) -> MemberOut:
    user, role = membership.user, roles.role_of(db, membership)
    spec = roles.spec(role)
    return MemberOut(
        user_id=user.id, tenant_id=membership.tenant_id, email=user.email, full_name=user.full_name, phone=user.phone,
        role=roles.public_key(role), role_id=role.id, role_name=role.name, full_access=spec.full_access,
        capabilities=sorted(c.value for c in effective_caps(spec, membership.access)),
        can_read_transcripts=membership.can_read_transcripts, can_export=membership.can_export,
        departments=membership.departments, extra_caps=sorted(c.value for c in membership.access.extra_caps),
        extension=membership.extension, is_active=membership.is_active,
        account_active=user.is_active, two_step_enabled=user.two_step_enabled, invite_status=membership.invite_status,
        shared_account=_shared(db, user.id, membership.tenant_id), created_at=membership.created_at,
        last_login_at=user.last_login_at, can_manage=_may_manage(scope, db, membership),
        can_resend=membership.accepted_at is None and _may_manage(scope, db, membership, Cap.MEMBERS_INVITE),
        can_edit_account=account_steward(db, scope, user))


def _check_departments(tenant: Tenant, departments: list[str] | None) -> None:
    """Names sent must be the organisation's departments. Checked only when sent, so a name a department has since
    lost never blocks saving anything else."""
    for name in departments or []:
        if name not in (tenant.department_extensions or {}):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNKNOWN_DEPARTMENT.format(name=name))


def _normalised(role: RoleSpec, access: Access) -> Access:
    try:
        return normalise_access(role, access)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


def _set_access(membership: Membership, access: Access) -> None:
    membership.can_read_transcripts, membership.can_export = access.can_read_transcripts, access.can_export
    membership.departments = None if access.departments is None else sorted(access.departments)
    membership.extra_caps = sorted(c.value for c in access.extra_caps)


def _extras(names: list[str]) -> frozenset[Cap]:
    """The extra permissions sent, as Caps: every name must be one of PERSON_GRANTABLE, or 422."""
    grantable = {c.value: c for c in PERSON_GRANTABLE}
    if any(name not in grantable for name in names):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            NOT_GRANTABLE.format(names=", ".join(c.value for c in PERSON_GRANTABLE)))
    return frozenset(grantable[name] for name in names)


def _refuse_extras_not_held(scope: "OrgScope", before: frozenset[Cap], after: frozenset[Cap]) -> None:
    """The subset rule for extras: every one added or taken away is one the actor holds (after their own switches and
    extras). Operators may give and take any. Checked on the normalised lists, so what an extra implies counts too."""
    if scope.is_operator:
        return
    if missing := (before ^ after) - scope.caps:
        labels = ", ".join(sorted(CAP_INFO[c].label for c in missing))
        raise HTTPException(status.HTTP_403_FORBIDDEN, EXTRA_NOT_HELD.format(labels=labels))


def _invites():
    from backend.routers import (
        invites,  # the router module: send, available and their messages
    )

    return invites


def add_member(db: Session, scope: "OrgScope", background: BackgroundTasks, spec: MemberInvite,
               request: Request | None = None) -> Membership:
    """Invite someone, or (an operator, or a new account with a password) add them at once.

    A new email makes the account too. An existing account gets a pending membership and an email saying they've
    been added; its password is never set or changed here. An operator may add an existing account directly."""
    invites = _invites()
    if not (scope.is_operator or scope.can(Cap.MEMBERS_INVITE)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
    tenant = scope.tenant
    role = roles.by_key_or_id(db, tenant.id, role_id=spec.role_id, key=spec.role)
    role_spec = roles.spec(role)
    if not can_grant(scope.role, scope.caps, role_spec):
        raise HTTPException(status.HTTP_403_FORBIDDEN, CANNOT_GRANT)
    if spec.departments is not None:
        _check_departments(tenant, spec.departments)
    default = default_access(role_spec)
    access = _normalised(role_spec, Access(
        default.can_read_transcripts if spec.can_read_transcripts is None else spec.can_read_transcripts,
        default.can_export if spec.can_export is None else spec.can_export,
        None if spec.departments is None else frozenset(spec.departments),
        _extras(spec.extra_caps or [])))
    if access.extra_caps and not (scope.is_operator or scope.can(Cap.MEMBERS_CHANGE_ROLE)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, EXTRAS_NEED_CHANGE_ROLE)
    _refuse_extras_not_held(scope, frozenset(), access.extra_caps)
    user = db.scalar(select(User).where(func.lower(User.email) == spec.email))
    if user is None:
        if spec.invite:
            if not invites.available(db):
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, invites.UNAVAILABLE)
            hashed = invites.unusable_password()
        else:
            if spec.password is None:
                raise field_error("password", PASSWORD_OR_INVITE, status.HTTP_422_UNPROCESSABLE_CONTENT)
            require_strong_password(db, spec.password)
            hashed = hash_password(spec.password)
        user = User(email=spec.email, hashed_password=hashed, full_name=spec.full_name, phone=spec.phone,
                    role=UserRole.member, needs_password=spec.invite)
        db.add(user)
    else:
        if user.is_super_admin:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, OPERATOR_EMAIL)
        existing = db.scalar(select(Membership).where(Membership.tenant_id == tenant.id,
                                                      Membership.user_id == user.id))
        if existing is not None:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                ALREADY_INVITED if existing.accepted_at is None else ALREADY_MEMBER)
        if spec.password is not None or (not spec.invite and not scope.is_operator):
            raise HTTPException(status.HTTP_409_CONFLICT, EXISTING_ACCOUNT)
        if spec.invite and not invites.available(db):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, invites.UNAVAILABLE)
    now = utcnow()
    membership = Membership(tenant_id=tenant.id, is_active=True, created_by_id=scope.user.id, created_at=now,
                            accepted_at=None if spec.invite else now, extension=spec.extension)
    roles.assign(membership, role)
    _set_access(membership, access)
    user.memberships.append(membership)
    db.flush()
    details = {"email": user.email, "role": role.name,
               "access": {"can_read_transcripts": access.can_read_transcripts, "can_export": access.can_export,
                          "departments": membership.departments, "extra_caps": membership.extra_caps}}
    target = {"target_type": "user", "target_id": user.id}
    if spec.invite:
        try:
            invites.send(db, background, membership)
        except Cooldown:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, invites.WAIT) from None
        audit_service.record_in(db, scope, "user.invited", request=request, details=details, **target)
    else:
        audit_service.record_in(db, scope, "user.created", request=request, details=details, **target)
    db.commit()
    db.refresh(membership)
    return membership


def _refuse_self_or_unmanageable(db: Session, scope: "OrgScope", membership: Membership,
                                  *caps: Cap) -> None:
    """Someone else, whose role the actor could give, and the actor holds one of `caps` (members.change_role when
    none is named). The routes check the capability too; this is the service's own check."""
    if membership.user_id == scope.user.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, SELF_CHANGE)
    if not scope.is_operator and not any(scope.can(c) for c in caps or (Cap.MEMBERS_CHANGE_ROLE,)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
    if not scope.is_operator and not can_manage(scope.role, scope.caps, roles.spec_of(db, membership)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, CANNOT_MANAGE)


def update_member(db: Session, scope: "OrgScope", membership: Membership, changes: MemberUpdate,
                  request: Request | None = None) -> Membership:
    """Role, switches, departments, extension, on or off: what's sent. A role change needs both managing the old role
    and granting the new one. The switches are normalised for the role (Owners and Admins: always full). Departments
    are checked only when sent. Refused (409) if it would leave the organisation without an active Owner."""
    _refuse_self_or_unmanageable(db, scope, membership)
    data = changes.model_dump(exclude_unset=True)
    current = roles.role_of(db, membership)
    role = current
    if data.get("role_id") is not None or data.get("role") is not None:
        role = roles.by_key_or_id(db, membership.tenant_id, role_id=data.get("role_id"), key=data.get("role"))
    role_spec = roles.spec(role)
    if role.id != current.id and not can_grant(scope.role, scope.caps, role_spec):
        raise HTTPException(status.HTTP_403_FORBIDDEN, CANNOT_GRANT)
    if data.get("departments") is not None:
        _check_departments(membership.tenant, data["departments"])
    before = membership.access
    departments = data.get("departments", membership.departments)
    access = _normalised(role_spec, Access(
        before.can_read_transcripts if data.get("can_read_transcripts") is None else data["can_read_transcripts"],
        before.can_export if data.get("can_export") is None else data["can_export"],
        None if departments is None else frozenset(departments),
        before.extra_caps if data.get("extra_caps") is None else _extras(data["extra_caps"])))
    _refuse_extras_not_held(scope, before.extra_caps, access.extra_caps)
    email, events = membership.user.email, []
    old = {"can_read_transcripts": before.can_read_transcripts, "can_export": before.can_export,
           "departments": None if before.departments is None else sorted(before.departments),
           "extra_caps": sorted(c.value for c in before.extra_caps)}
    with owner_guard(db, membership.tenant_id):
        if role.id != current.id:
            before_caps = sorted(c.value for c in roles.spec(current).caps)
            events.append(("user.role_changed", {"email": email, "from": current.name, "to": role.name,
                                                 "caps": {"before": before_caps,
                                                          "after": sorted(c.value for c in role_spec.caps)}}))
            roles.assign(membership, role)
        _set_access(membership, access)
        new = {"can_read_transcripts": membership.can_read_transcripts, "can_export": membership.can_export,
               "departments": membership.departments, "extra_caps": membership.extra_caps}
        if moved := {k: [old[k], new[k]] for k in old if old[k] != new[k]}:
            events.append(("user.access_changed", {"email": email, "changes": moved}))
        if "extension" in data and data["extension"] != membership.extension:
            events.append(("user.extension_changed", {"email": email, "from": membership.extension,
                                                      "to": data["extension"]}))
            membership.extension = data["extension"]
        if data.get("is_active") is not None and data["is_active"] != membership.is_active:
            membership.is_active = data["is_active"]
            if not membership.is_active and membership.accepted_at is None:
                # Switched on again later, an old link mustn't come back: it shows as failed, to be sent again.
                verification_codes.discard_link(db, membership.user, INVITE, str(membership.tenant_id))
                membership.invite_failed = membership.invite_sent_at is not None or membership.invite_failed
            events.append(("user.reactivated" if membership.is_active else "user.deactivated", {"email": email}))
        membership.updated_at = utcnow()
    for action, details in events:
        audit_service.record_in(db, scope, action, request=request, target_type="user",
                                target_id=membership.user_id, details=details)
    db.commit()
    db.refresh(membership)
    return membership


def remove_member(db: Session, scope: "OrgScope", membership: Membership, request: Request | None = None) -> None:
    """The membership goes. A pending one cancels the invite, and takes the account too when the invite made it and
    it belongs nowhere else. Refused (409) for the last active Owner."""
    pending_caps = (Cap.MEMBERS_CHANGE_ROLE, Cap.MEMBERS_INVITE) if membership.accepted_at is None else ()
    _refuse_self_or_unmanageable(db, scope, membership, *pending_caps)
    user, tenant_id, pending = membership.user, membership.tenant_id, membership.accepted_at is None
    from backend.services.reports import exports, templates  # here: templates imports this module

    with owner_guard(db, tenant_id):
        templates.remove_owned(db, scope, membership, request)
        files = exports.files_of_membership(db, membership.id)  # its downloads cascade with it; their files go after
        db.delete(membership)
    verification_codes.discard_link(db, user, INVITE, str(tenant_id))
    audit_service.record_in(db, scope, "user.invite_cancelled" if pending else "user.removed", request=request,
                            target_type="user", target_id=user.id, details={"email": user.email})
    if pending and user.needs_password and not user.is_super_admin and not _shared(db, user.id, tenant_id):
        db.delete(user)
    db.commit()
    exports.unlink_files(files)


def resend_invite(db: Session, scope: "OrgScope", membership: Membership, background: BackgroundTasks,
                  request: Request | None = None) -> Membership:
    """A new link for a pending membership; the earlier one stops working. One a minute, per person and
    organisation."""
    invites = _invites()
    _refuse_self_or_unmanageable(db, scope, membership, Cap.MEMBERS_INVITE, Cap.MEMBERS_CHANGE_ROLE)
    if membership.accepted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, ALREADY_JOINED)
    if not membership.is_active or not membership.user.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, invites.SWITCHED_OFF)
    if not invites.available(db):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, invites.UNAVAILABLE)
    try:
        invites.send(db, background, membership)
    except Cooldown:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, invites.WAIT) from None
    audit_service.record_in(db, scope, "user.invite_resent", request=request, target_type="user",
                            target_id=membership.user_id, details={"email": membership.user.email})
    db.commit()
    db.refresh(membership)
    return membership
