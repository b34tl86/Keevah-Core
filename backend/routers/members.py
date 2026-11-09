"""People in an organisation: list, invite, change role and access, switch off, remove, and (account stewards
only) sign-in details. The organisation is the path's; the rules are services/memberships.py's."""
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
from backend.dependencies import get_db, org_scope
from backend.models import Membership, User
from backend.permissions import Cap
from backend.schemas.member import (
    MemberAccountUpdate,
    MemberInvite,
    MemberOut,
    MemberUpdate,
)
from backend.services import (
    audit_service,
    memberships,
    security_mail,
    two_step,
    verification_codes,
)
from backend.services.auth_service import hash_password
from backend.services.memberships import (
    STEWARDS_ONLY,
    account_steward,
    find_member,
    member_out,
)
from backend.services.scope import OrgScope
from backend.services.security_policy import require_strong_password
from backend.services.session_service import revoke_all_sessions

router = APIRouter(prefix="/api/tenants/{tenant_id}/members", tags=["members"])

VIEW = org_scope(Cap.MEMBERS_VIEW)
INVITE = org_scope(Cap.MEMBERS_INVITE)
CHANGE = org_scope(Cap.MEMBERS_CHANGE_ROLE)
ANY_MANAGE = org_scope()  # removing: members.change_role, or members.invite for an invite not yet accepted
EMAIL_TAKEN = "A user with this email already exists"
OWN_DETAILS = "Change your own sign-in details from My account"


@router.get("", response_model=list[MemberOut])
def list_members(db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)):
    """Everyone in the organisation, pending invites and switched-off people included, by name."""
    rows = db.scalars(select(Membership).join(User, User.id == Membership.user_id)
                      .where(Membership.tenant_id == scope.tenant_id)
                      .options(selectinload(Membership.user).selectinload(User.factors))
                      .order_by(User.full_name, User.email))
    return [member_out(db, scope, m) for m in rows]


@router.post("", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def add_member(body: MemberInvite, request: Request, background: BackgroundTasks,
               db: Session = Depends(get_db), scope: OrgScope = Depends(INVITE)):
    return member_out(db, scope, memberships.add_member(db, scope, background, body, request))


@router.get("/{user_id}", response_model=MemberOut)
def get_member(user_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)):
    return member_out(db, scope, find_member(db, scope.tenant_id, user_id))


@router.put("/{user_id}", response_model=MemberOut)
def update_member(user_id: int, body: MemberUpdate, request: Request,
                  db: Session = Depends(get_db), scope: OrgScope = Depends(CHANGE)):
    """Partial: send only what changes."""
    membership = find_member(db, scope.tenant_id, user_id)
    return member_out(db, scope, memberships.update_member(db, scope, membership, body, request))


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(user_id: int, request: Request, db: Session = Depends(get_db),
                  scope: OrgScope = Depends(ANY_MANAGE)):
    """An invite not yet accepted is cancelled with members.invite or members.change_role; anyone who joined is
    removed with members.change_role."""
    membership = find_member(db, scope.tenant_id, user_id)
    cancelling = membership.accepted_at is None and scope.can(Cap.MEMBERS_INVITE)
    if not (scope.can(Cap.MEMBERS_CHANGE_ROLE) or cancelling):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
    memberships.remove_member(db, scope, membership, request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{user_id}/invite", response_model=MemberOut, status_code=status.HTTP_202_ACCEPTED)
def resend_invite(user_id: int, request: Request, background: BackgroundTasks,
                  db: Session = Depends(get_db), scope: OrgScope = Depends(INVITE)):
    membership = find_member(db, scope.tenant_id, user_id)
    return member_out(db, scope, memberships.resend_invite(db, scope, membership, background, request))


def _steward_target(db: Session, scope: OrgScope, user_id: int) -> User:
    target = find_member(db, scope.tenant_id, user_id).user
    if target.id == scope.user.id:  # your own need your current password, so a borrowed session can't take them
        raise HTTPException(status.HTTP_400_BAD_REQUEST, OWN_DETAILS)
    if not account_steward(db, scope, target):
        raise HTTPException(status.HTTP_403_FORBIDDEN, STEWARDS_ONLY)
    return target


def _audit(db: Session, scope: OrgScope, action: str, target: User, request: Request, **details) -> None:
    audit_service.record_in(db, scope, action, request=request, target_type="user", target_id=target.id,
                            details={"email": target.email, **details})


@router.put("/{user_id}/account", response_model=MemberOut)
def update_account(user_id: int, body: MemberAccountUpdate, request: Request, background: BackgroundTasks,
                   db: Session = Depends(get_db), scope: OrgScope = Depends(CHANGE)):
    """Name, email, phone and password of someone who belongs to this organisation alone (an account steward's).
    A new email or password signs them out everywhere and is emailed to them, as on the old Users page."""
    target = _steward_target(db, scope, user_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("password") is not None:
        require_strong_password(db, changes["password"])
    old_email, changed = target.email, {}
    for field in ("full_name", "email"):
        if changes.get(field) is not None and changes[field] != getattr(target, field):
            changed[field] = [getattr(target, field), changes[field]]
            setattr(target, field, changes[field])
    if "phone" in changes and changes["phone"] != target.phone:  # null clears it
        changed["phone"] = [target.phone, changes["phone"]]
        target.phone = changes["phone"]
    if changed:
        _audit(db, scope, "user.updated", target, request, changes=changed)
    if "email" in changed:
        # Their sign-in address moved: sign them out everywhere, and drop what went to the old address.
        verification_codes.discard(db, target, verification_codes.EMAIL_CHANGE)
        verification_codes.discard(db, target, verification_codes.PASSWORD_RESET)
        memberships.withdraw_invites(db, target)  # so did an invite link: it's sent again from the Members page
        revoke_all_sessions(db, target)
    if changes.get("password") is not None:
        target.hashed_password, target.needs_password = hash_password(changes["password"]), False
        # A link still out would ask them for a password they now have: their invites here are done.
        verification_codes.discard(db, target, verification_codes.INVITE)
        now = utcnow()
        for m in target.memberships:
            if m.accepted_at is None:
                m.accepted_at, m.invite_sent_at, m.invite_failed, m.updated_at = now, None, False, now
        revoke_all_sessions(db, target)
        _audit(db, scope, "user.password_reset", target, request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN) from None
    if "email" in changed:
        security_mail.notify(db, background, old_email, security_mail.email_changed(target.email))
    if changes.get("password") is not None:
        security_mail.notify(db, background, target.email, security_mail.PASSWORD_RESET_BY_ADMIN)
    return member_out(db, scope, find_member(db, scope.tenant_id, user_id))


@router.post("/{user_id}/two-step/reset", status_code=status.HTTP_204_NO_CONTENT)
def reset_two_step(user_id: int, request: Request, background: BackgroundTasks,
                   db: Session = Depends(get_db), scope: OrgScope = Depends(CHANGE)):
    """For someone who lost their authenticator app and recovery codes: two-step off, signed out everywhere. If the
    policy requires it, they set it up again at their next sign-in."""
    target = _steward_target(db, scope, user_id)
    if two_step.is_enrolled(db, target):
        two_step.disable(db, target)
        revoke_all_sessions(db, target)
        _audit(db, scope, "user.two_step_reset", target, request)
        db.commit()
        security_mail.notify(db, background, target.email, security_mail.TWO_STEP_RESET)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
