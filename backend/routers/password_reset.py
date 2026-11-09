"""Forgot password: a code emailed to the account's address, then a new password.

Public, so it never reveals whether an address has an account: the same answer and roughly the same time
either way (the email itself is sent after the response). Two-step sign-in still applies afterwards, so access
to someone's inbox alone isn't a way in.
"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.dependencies import get_db
from backend.middleware.rate_limit import CODE_LIMIT, RESET_REQUEST_LIMIT, limiter
from backend.models import User
from backend.schemas.account import ResetConfirm, ResetRequest
from backend.services import (
    audit_service,
    security_mail,
    session_service,
    sign_in,
    verification_codes,
)
from backend.services.auth_service import hash_password
from backend.services.email_service import resolve_smtp_config
from backend.services.errors import field_error
from backend.services.memberships import pending_memberships
from backend.services.security_policy import require_strong_password
from backend.services.verification_codes import PASSWORD_RESET, CodeError, Cooldown

router = APIRouter(tags=["password reset"])

SENT = "If that address belongs to an active account, we've emailed a code. It works for 15 minutes."
NOT_SET_UP = "Password reset by email isn't set up. Ask an administrator to reset your password."
BAD_CODE = "That code is wrong or has expired."


def _account(db: Session, email: str) -> User | None:
    """An account that may reset its password: one that can sign in, or one still invited to an organisation that is
    on (choosing a password this way accepts the invite, as it always has)."""
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        return None
    return user if sign_in.blocked_reason(db, user) is None or pending_memberships(db, user) else None


@router.post("/auth/password-reset/request", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit(RESET_REQUEST_LIMIT)
def request_reset(request: Request, body: ResetRequest, background: BackgroundTasks, db: Session = Depends(get_db)):
    config = resolve_smtp_config(db)
    if config is None:  # about the system, not the address, so it reveals nothing about accounts
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NOT_SET_UP)
    user = _account(db, body.email)
    if user is None:
        verification_codes.burn()
        return {"message": SENT}
    try:
        code = verification_codes.issue(db, user, PASSWORD_RESET)
    except Cooldown:  # asked again within a minute: the earlier code still works
        return {"message": SENT}
    audit_service.record(db, "auth.password_reset_requested", tenant_id=None, request=request, subject=user.email)
    db.commit()
    background.add_task(security_mail.send_code, config, user.email, PASSWORD_RESET, code)
    return {"message": SENT}


@router.post("/auth/password-reset/confirm")
@limiter.limit(CODE_LIMIT)
def confirm_reset(request: Request, body: ResetConfirm, background: BackgroundTasks, db: Session = Depends(get_db)):
    user = _account(db, body.email)
    try:
        if user is None:
            verification_codes.burn()
            raise CodeError("invalid")
        row = verification_codes.verify(db, user, PASSWORD_RESET, body.code)
    except CodeError as problem:
        audit_service.record(db, "auth.password_reset_failed", tenant_id=None, request=request, outcome="failure",
                             subject=body.email,
                             details={"reason": problem.reason})
        db.commit()  # keeps the used-up attempt
        raise field_error("code", BAD_CODE) from None
    # A weak password is refused before the code is spent, so it can be tried again with a better one.
    require_strong_password(db, body.new_password, "new_password")
    hashed = hash_password(body.new_password)  # slow: done before the spend, which takes the write lock
    # Spent first, in one statement: of two requests that found the code live at the same moment, one wins.
    if not verification_codes.spend(db, row):
        db.rollback()
        raise field_error("code", BAD_CODE)
    user.hashed_password = hashed
    session_service.revoke_all_sessions(db, user)  # every device, and any sign-in waiting for a code
    # They have a password now: a pending invite link just joins (it no longer asks for one), and stays live.
    user.needs_password = False
    audit_service.record(db, "auth.password_reset_completed", tenant_id=None, actor=user, request=request,
                         subject=user.email)
    db.commit()
    security_mail.notify(db, background, user.email, security_mail.PASSWORD_RESET_BY_EMAIL)
    return {"message": "Password changed. Sign in with your new password."}
