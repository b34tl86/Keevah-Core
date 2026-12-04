"""Changes people make to their own account. The routes parse and shape; the rules live here."""
from fastapi import HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models import User
from backend.schemas.account import ProfileUpdate
from backend.services import audit_service, security_mail, sign_in, verification_codes
from backend.services.auth_service import verify_password
from backend.services.email_service import resolve_smtp_config
from backend.services.errors import field_error
from backend.services.memberships import withdraw_invites
from backend.services.verification_codes import EMAIL_CHANGE, CodeError, Cooldown

WRONG_PASSWORD = "Your current password is incorrect"
EMAIL_TAKEN = "That email address is already used by another account."
SAME_EMAIL = "That's already your email address."
CODE_PROBLEMS = {
    "invalid": "That code isn't right.",
    "expired": "That code has expired. Ask for a new one.",
    "locked": "Too many wrong codes. Ask for a new one.",
}


def require_current_password(db: Session, request: Request, user: User, password: str, failure_action: str) -> None:
    """Re-authentication, so a borrowed session can't take the account over. A failure is audited and committed
    before the 400, so it survives the request's rollback."""
    if verify_password(password, user.hashed_password):
        return
    audit_service.record(db, failure_action, tenant_id=None, actor=user, request=request, outcome="failure",
                         target_type="user",
                         target_id=user.id)
    db.commit()
    raise field_error("current_password", WRONG_PASSWORD)


def update_profile(db: Session, request: Request, user: User, body: ProfileUpdate) -> None:
    """Name, phone and (operators only) time zone, whichever were sent; null or blank clears the phone or zone.
    Records what changed."""
    changed: dict[str, list] = {}
    if body.full_name is not None and body.full_name != user.full_name:
        changed["full_name"] = [user.full_name, body.full_name]
        user.full_name = body.full_name
    if "phone" in body.model_fields_set and body.phone != user.phone:
        changed["phone"] = [user.phone, body.phone]
        user.phone = body.phone
    if "time_zone" in body.model_fields_set:
        if not user.is_super_admin:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only super admins have a time zone of their own.")
        if body.time_zone != user.time_zone:
            changed["time_zone"] = [user.time_zone, body.time_zone]
            user.time_zone = body.time_zone
    if changed:
        audit_service.record(db, "auth.profile_updated", tenant_id=None, actor=user, request=request,
                             target_type="user",
                             target_id=user.id, details={"changes": changed})
    db.commit()


def _email_taken(db: Session, email: str, user: User) -> bool:
    return db.scalar(select(User.id).where(User.email == email, User.id != user.id)) is not None


def request_email_change(db: Session, request: Request, response: Response, user: User, new_email: str) -> str:
    """"code_sent": a code went to the new address and must be confirmed. "changed": no email server is set up,
    so the password alone confirmed it and the address is already changed."""
    if new_email == user.email:
        raise field_error("new_email", SAME_EMAIL)
    config = resolve_smtp_config(db)
    if config is None:
        # Without an email server the change is immediate, so a taken address can only be refused outright.
        if _email_taken(db, new_email, user):
            raise field_error("new_email", EMAIL_TAKEN, status.HTTP_409_CONFLICT)
        _apply_email(db, request, response, user, new_email)
        return "changed"
    if _email_taken(db, new_email, user):
        # Same answer as a free address, and nothing is sent: no way to test which addresses have accounts.
        audit_service.record(db, "auth.email_change_requested", tenant_id=None, actor=user, request=request,
                             target_type="user",
                             target_id=user.id, details={"to": new_email, "sent": False})
        db.commit()
        return "code_sent"
    try:
        code = verification_codes.issue(db, user, EMAIL_CHANGE, target=new_email)
    except Cooldown:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Wait a minute before asking for another code.") from None
    audit_service.record(db, "auth.email_change_requested", tenant_id=None, actor=user, request=request,
                         target_type="user",
                         target_id=user.id, details={"to": new_email})
    db.commit()  # before sending: SQLite would otherwise hold its write lock for the whole SMTP exchange
    if not security_mail.send_code(config, new_email, EMAIL_CHANGE, code):
        verification_codes.discard(db, user, EMAIL_CHANGE)
        db.commit()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "We couldn't send the email. Try again later.")
    return "code_sent"


def confirm_email_change(db: Session, request: Request, response: Response, user: User, code: str) -> str:
    """Apply the address the code was sent to. Returns the old address, for a notice."""
    try:
        row = verification_codes.verify(db, user, EMAIL_CHANGE, code)
    except CodeError as problem:
        audit_service.record(db, "auth.email_change_failed", tenant_id=None, actor=user, request=request,
                             outcome="failure",
                             target_type="user", target_id=user.id, details={"reason": problem.reason})
        db.commit()
        raise field_error("code", CODE_PROBLEMS[problem.reason]) from None
    new_email = row.target or ""
    if not verification_codes.spend(db, row):  # of two requests with the same code, one wins
        db.rollback()
        raise field_error("code", CODE_PROBLEMS["invalid"])
    if _email_taken(db, new_email, user):
        db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN)
    old_email = user.email
    _apply_email(db, request, response, user, new_email)
    return old_email


def _apply_email(db: Session, request: Request, response: Response, user: User, new_email: str) -> None:
    """The address is how you sign in: like a password change, other devices are signed out."""
    old_email = user.email
    user.email = new_email
    verification_codes.discard(db, user, verification_codes.PASSWORD_RESET)  # it went to the old address
    withdraw_invites(db, user)  # so did any invite link: each shows as failed, to be sent again
    audit_service.record(db, "auth.email_changed", tenant_id=None, actor=user, request=request, target_type="user",
                         target_id=user.id, details={"from": old_email, "to": new_email})
    sign_in.renew_this_device(db, request, response, user)
    try:
        db.commit()
    except IntegrityError:  # taken between the check and the commit
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN) from None
