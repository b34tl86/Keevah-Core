"""Accounts across the platform, for operators only: every login and how many organisations it belongs to; new super
admins; editing a login; switching a login off everywhere; resetting two-step sign-in.

People in an organisation (inviting, roles, access, removing) are the members routes' (routers/members.py).
"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from backend.dependencies import get_db, platform_operator
from backend.models import MemberRole, Membership, Role, User, UserRole
from backend.schemas.user import AccountOut, AccountUpdate, OperatorCreate
from backend.services import audit_service, roles, security_mail, two_step, verification_codes
from backend.services.auth_service import hash_password
from backend.services.memberships import LAST_OWNER, active_owner_count, withdraw_invites
from backend.services.reports import exports, templates
from backend.services.security_policy import require_strong_password
from backend.services.session_service import revoke_all_sessions

router = APIRouter(prefix="/api/users", tags=["users"])

EMAIL_TAKEN = "A user with this email already exists"
USER_NOT_FOUND = "User not found"


def _audit(db: Session, action: str, actor: User, target: User, request: Request, **details) -> None:
    """An account line: it belongs to no one organisation."""
    audit_service.record(db, action, tenant_id=None, actor=actor, actor_role="super_admin", request=request,
                         target_type="user", target_id=target.id, details={"email": target.email, **details})


def _out(db: Session, user: User) -> AccountOut:
    count = db.scalar(select(func.count(Membership.id)).where(Membership.user_id == user.id)) or 0
    return AccountOut.model_validate(user).model_copy(update={"organisations": count})


def _account(db: Session, user_id: int) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, USER_NOT_FOUND)
    return target


def _owned(db: Session, user: User) -> list[int]:
    """The organisations this login is a switched-on, accepted Owner of."""
    return list(db.scalars(select(Membership.tenant_id).outerjoin(Role, Role.id == Membership.role_id).where(
        Membership.user_id == user.id, roles.key_is(MemberRole.owner.value), Membership.is_active.is_(True),
        Membership.accepted_at.is_not(None))))


def _switch_off(db: Session, user: User) -> None:
    """Off everywhere: refused (409) when that leaves any organisation it owns with no active Owner."""
    owned = _owned(db, user)
    before = {tenant_id: active_owner_count(db, tenant_id) for tenant_id in owned}
    user.is_active = False
    db.flush()
    if any(count > 0 and active_owner_count(db, tenant_id) == 0 for tenant_id, count in before.items()):
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, LAST_OWNER)
    withdraw_invites(db, user)  # switched on again within 72 hours, an old link mustn't come back
    revoke_all_sessions(db, user)


@router.get("", response_model=list[AccountOut])
def list_accounts(db: Session = Depends(get_db), _operator: User = Depends(platform_operator)):
    users = db.scalars(select(User).options(selectinload(User.factors)).order_by(User.email))
    return [_out(db, user) for user in users]


@router.post("", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
def create_operator(body: OperatorCreate, request: Request, db: Session = Depends(get_db),
                    operator: User = Depends(platform_operator)):
    """A new super admin, with a password set now. Members are added per organisation (members routes)."""
    require_strong_password(db, body.password)
    user = User(email=body.email, hashed_password=hash_password(body.password), full_name=body.full_name,
                phone=body.phone, role=UserRole.super_admin)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN) from None
    _audit(db, "user.created", operator, user, request, role=UserRole.super_admin.value)
    db.commit()
    db.refresh(user)
    return _out(db, user)


@router.get("/{user_id}", response_model=AccountOut)
def get_account(user_id: int, db: Session = Depends(get_db), _operator: User = Depends(platform_operator)):
    return _out(db, _account(db, user_id))


@router.put("/{user_id}", response_model=AccountOut)
def update_account(user_id: int, body: AccountUpdate, request: Request, background: BackgroundTasks,
                   db: Session = Depends(get_db), operator: User = Depends(platform_operator)):
    """Name, email, phone, password, and on or off everywhere. Your own password and email change from My account,
    where they ask for your current password."""
    target = _account(db, user_id)
    changes = body.model_dump(exclude_unset=True)
    if target.id == operator.id and changes.get("is_active") is False:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot switch off your own account")
    if target.id == operator.id and changes.get("password") is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Change your own password from My account")
    if target.id == operator.id and changes.get("email") not in (None, target.email):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Change your own email from My account")
    if changes.get("password") is not None:
        require_strong_password(db, changes["password"])
    old_email, changed = target.email, {}
    for field in ("full_name", "email"):
        if changes.get(field) is not None and changes[field] != getattr(target, field):
            changed[field] = [getattr(target, field), changes[field]]
            setattr(target, field, changes[field])
    if "phone" in changes and changes["phone"] != target.phone:
        changed["phone"] = [target.phone, changes["phone"]]
        target.phone = changes["phone"]
    if changed:
        _audit(db, "user.updated", operator, target, request, changes=changed)
    if "email" in changed:
        verification_codes.discard(db, target, verification_codes.EMAIL_CHANGE)
        verification_codes.discard(db, target, verification_codes.PASSWORD_RESET)
        withdraw_invites(db, target)
        revoke_all_sessions(db, target)
    if changes.get("password") is not None:
        target.hashed_password, target.needs_password = hash_password(changes["password"]), False
        revoke_all_sessions(db, target)
        _audit(db, "user.password_reset", operator, target, request)
    if changes.get("is_active") is not None and changes["is_active"] != target.is_active:
        if changes["is_active"]:
            target.is_active = True
        else:
            _switch_off(db, target)
        _audit(db, "user.reactivated" if target.is_active else "user.deactivated", operator, target, request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN) from None
    if "email" in changed:
        security_mail.notify(db, background, old_email, security_mail.email_changed(target.email))
    if changes.get("password") is not None:
        security_mail.notify(db, background, target.email, security_mail.PASSWORD_RESET_BY_ADMIN)
    db.refresh(target)
    return _out(db, target)


@router.post("/{user_id}/two-step/reset", status_code=status.HTTP_204_NO_CONTENT)
def reset_two_step(user_id: int, request: Request, background: BackgroundTasks,
                   db: Session = Depends(get_db), operator: User = Depends(platform_operator)):
    target = _account(db, user_id)
    if target.id == operator.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Turn off your own two-step sign-in from My account")
    if two_step.is_enrolled(db, target):
        two_step.disable(db, target)
        revoke_all_sessions(db, target)
        _audit(db, "user.two_step_reset", operator, target, request)
        db.commit()
        security_mail.notify(db, background, target.email, security_mail.TWO_STEP_RESET)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def switch_off_account(user_id: int, request: Request, db: Session = Depends(get_db),
                       operator: User = Depends(platform_operator)):
    """Switch a login off everywhere: signed out of every organisation, its invites withdrawn. Refused (409) if it is
    the last active Owner of any organisation."""
    target = _account(db, user_id)
    if target.id == operator.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot switch off your own account")
    if target.is_active:
        _switch_off(db, target)
        _audit(db, "user.deactivated", operator, target, request)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{user_id}/permanent", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(user_id: int, request: Request, db: Session = Depends(get_db),
                   operator: User = Depends(platform_operator)):
    """Permanently delete a user or operator account. Refused (400) for own account, or (409) if it is the last active
    Owner of any organisation."""
    target = _account(db, user_id)
    if target.id == operator.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot delete your own account")
    owned = _owned(db, target)
    if any(active_owner_count(db, tenant_id) <= 1 for tenant_id in owned):
        raise HTTPException(status.HTTP_409_CONFLICT, LAST_OWNER)
    revoke_all_sessions(db, target)
    _audit(db, "user.deleted", operator, target, request,
           full_name=target.full_name, is_super_admin=target.is_super_admin)
    templates.remove_owned_by_account(db, target, operator, request)
    files = exports.files_of_user(db, target.id)  # its downloads cascade with it; their files go at once (Q7)
    db.delete(target)
    db.commit()
    exports.unlink_files(files)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
