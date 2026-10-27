from typing import NoReturn

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from backend.database import utcnow
from backend.dependencies import ADMIN_ROLES, get_db, require_role
from backend.models import Tenant, User, UserRole
from backend.routers import invites
from backend.schemas.user import UserCreate, UserOut, UserUpdate
from backend.services import audit_service, security_mail, two_step, verification_codes
from backend.services.auth_service import hash_password
from backend.services.memberships import (
    legacy_membership,
    legacy_write,
    mirror_legacy_user,
)
from backend.services.security_policy import require_strong_password
from backend.services.session_service import revoke_all_sessions
from backend.services.verification_codes import Cooldown


def _audit(db: Session, action: str, actor: User, target: User, request: Request, **details) -> None:
    audit_service.record(db, action, actor=actor, request=request, tenant_id=target.tenant_id,
                         target_type="user", target_id=target.id, details={"email": target.email, **details})

router = APIRouter(prefix="/api/users", tags=["users"])


def _is_super(user: User) -> bool:
    return user.role == UserRole.super_admin


def _get_user_in_scope(db: Session, actor: User, user_id: int) -> User:
    target = db.get(User, user_id)
    in_scope = target is not None and (
        _is_super(actor) or (target.tenant_id is not None and target.tenant_id == actor.tenant_id)
    )
    if not in_scope:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return target


def _email_conflict(exc: IntegrityError) -> NoReturn:
    """409 when the conflict is the one a person can cause: an email someone else already signs in with. Anything
    else (a second membership, say) is a bug, and is raised as it is rather than passed off as a taken email."""
    if "users.email" not in str(exc.orig):
        raise exc
    raise HTTPException(status.HTTP_409_CONFLICT, "A user with this email already exists") from None


def _revoke_sessions(db: Session, user: User) -> None:
    revoke_all_sessions(db, user)


# On or off lives on the membership. The account's own is_active is an operator's switch for the login itself, which
# these routes never write for a member: someone switched off here can then be switched on from the Members page.
LOGIN_OFF = "This person's sign-in is switched off everywhere, so they can't be switched on here."


def _switched_on(user: User) -> bool:
    """On for this page: the login, and their membership in the organisation (an operator has only the login)."""
    membership = legacy_membership(user)
    return user.is_active and (membership is None or membership.is_active)


def _switch(db: Session, user: User, on: bool) -> None:
    """An operator's login, or a member's membership in their organisation. A member the first-start move left
    without one gets it now (mirror_legacy_user), so the switch has somewhere to live and can be undone here."""
    if user.is_super_admin:  # the login is all an operator has
        user.is_active = on
        return
    membership = legacy_membership(user) or mirror_legacy_user(db, user)
    if membership is None:  # a member account with no membership here: nothing this page can switch
        raise HTTPException(status.HTTP_409_CONFLICT, "This person has no membership of this organisation to switch.")
    membership.is_active = on
    membership.updated_at = utcnow()


def _out(user: User) -> UserOut:
    return UserOut.model_validate(user).model_copy(update={"is_active": _switched_on(user)})


def _placement(db: Session, actor: User, role: UserRole, tenant_id: int | None) -> int | None:
    """Whether `actor` may add someone with `role`, and to which organisation (returned). The same rules whether
    they set a password or send an invite: an admin adds only to their own organisation and never a super
    admin; a super admin names an active organisation for every role but super admin."""
    if not _is_super(actor):
        if role == UserRole.super_admin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins cannot create super-admins")
        if tenant_id is not None and tenant_id != actor.tenant_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins can only add users to their own organisation")
        tenant_id = actor.tenant_id

    if role == UserRole.super_admin and tenant_id is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Super-admins cannot belong to a tenant")
    if role != UserRole.super_admin:
        tenant = db.get(Tenant, tenant_id) if tenant_id is not None else None
        if tenant is None or not tenant.is_active:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "An active tenant_id is required for this role")
    return tenant_id


@router.get("", response_model=list[UserOut])
def list_users(
    tenant_id: int | None = None,
    db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES)),
):
    query = select(User).options(selectinload(User.factors), selectinload(User.memberships)).order_by(User.email)
    if not _is_super(actor):
        query = query.where(User.tenant_id == actor.tenant_id)
    elif tenant_id is not None:
        query = query.where(User.tenant_id == tenant_id)
    return [_out(user) for user in db.scalars(query)]


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreate, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES)),
):
    """With a password set now, or with `invite`: they're emailed a link to choose their own."""
    tenant_id = _placement(db, actor, body.role, body.tenant_id)
    if body.invite:
        if not invites.available(db):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, invites.UNAVAILABLE)
        hashed_password = invites.unusable_password()
    else:
        require_strong_password(db, body.password)
        hashed_password = hash_password(body.password)
    user = User(
        email=body.email, hashed_password=hashed_password, full_name=body.full_name,
        role=body.role, tenant_id=tenant_id, phone=body.phone,
        needs_password=body.invite,  # until they choose one from the link (or have one set another way)
    )
    try:
        # One transaction with their membership, invited from the start when they're invited. The first admin of
        # an organisation with no active Owner becomes its Owner.
        with legacy_write(db, user):
            db.add(user)
            db.flush()  # a taken email fails here
            _audit(db, "user.created", actor, user, request, role=user.role.value)
            if body.invite:
                invites.send(db, background, user)  # a brand-new person has no earlier link, so no cooldown
                _audit(db, "user.invited", actor, user, request, role=user.role.value)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _email_conflict(exc)
    db.refresh(user)
    return _out(user)


@router.post("/{user_id}/invite", response_model=UserOut, status_code=status.HTTP_202_ACCEPTED)
def resend_invite(
    user_id: int, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES)),
):
    """Email a pending (or undelivered) invite again, with a new link: the earlier one stops working."""
    target = _get_user_in_scope(db, actor, user_id)
    _placement(db, actor, target.role, target.tenant_id)
    if not _switched_on(target):
        raise HTTPException(status.HTTP_409_CONFLICT, invites.SWITCHED_OFF)
    if target.invite_status is None:
        raise HTTPException(status.HTTP_409_CONFLICT, invites.ALREADY_SET)
    if not invites.available(db):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, invites.UNAVAILABLE)
    try:
        with legacy_write(db, target):
            invites.send(db, background, target)
    except Cooldown:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, invites.WAIT) from None
    _audit(db, "user.invite_resent", actor, target, request)
    db.commit()
    db.refresh(target)
    return _out(target)


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES))):
    return _out(_get_user_in_scope(db, actor, user_id))


@router.put("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, body: UserUpdate, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES)),
):
    target = _get_user_in_scope(db, actor, user_id)
    changes = body.model_dump(exclude_unset=True)

    if target.id == actor.id and ("role" in changes or "is_active" in changes):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot change your own role or status")
    if target.id == actor.id and changes.get("password") is not None:
        # Your own password needs your current one (POST /auth/password), so a borrowed session can't reset it.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Change your own password from My account")
    if target.id == actor.id and changes.get("email") is not None and changes["email"] != target.email:
        # Likewise your own sign-in address: My account asks for your password and confirms the new address.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Change your own email from My account")
    if "role" in changes and not _is_super(actor) and changes["role"] == UserRole.super_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins cannot grant super-admin")
    if "role" in changes and (changes["role"] == UserRole.super_admin) != (target.tenant_id is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Super-admin role and tenant membership are exclusive")
    if changes.get("password") is not None:
        require_strong_password(db, changes["password"])
    if changes.get("is_active") is True and not target.is_active and not target.is_super_admin:
        # Their login itself is off: an operator's switch, never written here for a member. Refused before anything
        # changes, so nothing is revoked or recorded for a switch-on that couldn't happen.
        raise HTTPException(status.HTTP_409_CONFLICT, LOGIN_OFF)

    old_email = target.email
    changed: dict[str, list] = {}
    try:
        # Their membership follows: role, on or off, invite. Refused (409) if it would leave no active Owner.
        with legacy_write(db, target):
            for field in ("full_name", "email", "role"):
                if changes.get(field) is not None and changes[field] != getattr(target, field):
                    before, after = getattr(target, field), changes[field]
                    changed[field] = [getattr(before, "value", before), getattr(after, "value", after)]
                    setattr(target, field, after)
            if "phone" in changes and changes["phone"] != target.phone:  # null clears it
                changed["phone"] = [target.phone, changes["phone"]]
                target.phone = changes["phone"]
            if changed:
                _audit(db, "user.updated", actor, target, request, changes=changed)
            if "email" in changed:
                # Their sign-in address moved: sign them out everywhere, and drop any address change they had pending.
                verification_codes.discard(db, target, verification_codes.EMAIL_CHANGE)
                verification_codes.discard(db, target, verification_codes.PASSWORD_RESET)  # went to the old address
                verification_codes.withdraw_invite(db, target)  # so did an invite link: it's sent again from here
                _revoke_sessions(db, target)
            if changes.get("password") is not None:
                target.hashed_password = hash_password(changes["password"])
                verification_codes.cancel_invite(db, target)  # an invite link still out would overwrite it
                _revoke_sessions(db, target)
                _audit(db, "user.password_reset", actor, target, request)
            if changes.get("is_active") is not None and changes["is_active"] != _switched_on(target):
                _switch(db, target, changes["is_active"])
                _revoke_sessions(db, target)
                if not changes["is_active"]:
                    verification_codes.withdraw_invite(db, target)  # switched on again, an old link mustn't return
                _audit(db, "user.reactivated" if changes["is_active"] else "user.deactivated", actor, target, request)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _email_conflict(exc)
    if "email" in changed:
        security_mail.notify(db, background, old_email, security_mail.email_changed(target.email))
    if changes.get("password") is not None:
        security_mail.notify(db, background, target.email, security_mail.PASSWORD_RESET_BY_ADMIN)
    db.refresh(target)
    return _out(target)


@router.post("/{user_id}/two-step/reset", status_code=status.HTTP_204_NO_CONTENT)
def reset_two_step(
    user_id: int, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES)),
):
    """For someone who lost their authenticator app and recovery codes: turns two-step off and signs them out
    everywhere. If the policy requires it, they set it up again at their next sign-in."""
    target = _get_user_in_scope(db, actor, user_id)
    if target.id == actor.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Turn off your own two-step sign-in from My account")
    if two_step.is_enrolled(db, target):
        two_step.disable(db, target)
        _revoke_sessions(db, target)
        _audit(db, "user.two_step_reset", actor, target, request)
        db.commit()
        security_mail.notify(db, background, target.email, security_mail.TWO_STEP_RESET)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def deprovision_user(
    user_id: int, request: Request,
    db: Session = Depends(get_db), actor: User = Depends(require_role(ADMIN_ROLES)),
):
    target = _get_user_in_scope(db, actor, user_id)
    if target.id == actor.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deprovision your own account")
    if _switched_on(target):
        with legacy_write(db, target):  # refused (409) if they're the organisation's last active Owner
            _switch(db, target, False)
            _revoke_sessions(db, target)
            verification_codes.withdraw_invite(db, target)
            _audit(db, "user.deactivated", actor, target, request)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
