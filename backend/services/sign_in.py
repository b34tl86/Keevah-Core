"""Finishing a sign-in: the only place a session starts after a password, and where its cookies are set.

A sign-in is complete when the password is right and, for anyone using two-step sign-in, the code too.
"""
import math
from datetime import timedelta

from fastapi import HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.dependencies import ACCESS_COOKIE, REFRESH_COOKIE
from backend.middleware.csrf import CSRF_COOKIE, new_csrf_token
from backend.models import User, UserSession
from backend.services import (
    audit_service,
    device_info,
    login_challenge,
    session_service,
    two_step,
)
from backend.services.auth_service import create_access_token, create_refresh_token
from backend.services.scope import has_usable_membership
from backend.services.security_policy import get_policy, requires_two_step

REFRESH_COOKIE_PATH = "/auth"
NO_STORE = {"Cache-Control": "no-store"}  # responses carrying an authenticator secret or recovery codes
DONE = "none"  # no second step: sign the user in
VERIFY = login_challenge.VERIFY  # ask for a code
ENROL = login_challenge.ENROL  # two-step is required but not set up yet: set it up first


def set_session_cookies(response: Response, user: User, session: UserSession, db: Session) -> None:
    """Token and cookie lifetimes come from the sign-in security policy (access minutes, session days)."""
    policy = get_policy(db)
    claims = {"sub": str(user.id), "ver": user.session_version, "sid": session.id}
    secure = settings.cookies_secure
    response.set_cookie(
        ACCESS_COOKIE, create_access_token(claims, policy.access_ttl),
        max_age=int(policy.access_ttl.total_seconds()),
        httponly=True, secure=secure, samesite="strict", path="/",
    )
    response.set_cookie(
        REFRESH_COOKIE, create_refresh_token({**claims, "jti": session.current_jti}, policy.session_ttl),
        max_age=int(policy.session_ttl.total_seconds()),
        httponly=True, secure=secure, samesite="strict", path=REFRESH_COOKIE_PATH,
    )
    response.set_cookie(CSRF_COOKIE, new_csrf_token(), httponly=False, secure=secure, samesite="strict", path="/")


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
    clear_challenge_cookie(response)


def set_challenge_cookie(response: Response, token: str) -> None:
    response.set_cookie(login_challenge.COOKIE, token, max_age=int(login_challenge.TTL.total_seconds()),
                        httponly=True, secure=settings.cookies_secure, samesite="strict",
                        path=login_challenge.COOKIE_PATH)


def clear_challenge_cookie(response: Response) -> None:
    response.delete_cookie(login_challenge.COOKIE, path=login_challenge.COOKIE_PATH)


def refuse_if_locked(db: Session, request: Request, email: str, user: User | None) -> None:
    """Per-account lockout on top of the per-address limit, so many addresses can't brute-force one account.
    Wrong passwords and wrong two-step codes both count.

    Unknown emails lock the same way, or the different answer would reveal which accounts exist.
    """
    policy = get_policy(db)
    window = timedelta(minutes=policy.lockout_minutes)
    failures = audit_service.recent_login_failures(db, email, window)
    if len(failures) < policy.lockout_threshold:
        return
    unlock_at = failures[-policy.lockout_threshold] + window  # when one fewer than the threshold remain
    retry_after = max(1, math.ceil((unlock_at - utcnow()).total_seconds()))
    audit_service.record(db, "auth.login_blocked", request=request, outcome="denied", subject=email,
                         tenant_id=user.tenant_id if user else None)
    db.commit()
    minutes = math.ceil(retry_after / 60)
    raise HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        f"Too many failed sign-in attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
        headers={"Retry-After": str(retry_after)},
    )


def blocked_reason(db: Session, user: User) -> str | None:
    """Why this account can't sign in now, as recorded in the audit trail; None if it can. A member needs one usable
    membership: switched on, accepted, in an organisation that is on. One organisation switched off blocks only
    that membership."""
    if not user.is_active:
        return "inactive_account"
    if not user.is_super_admin and not has_usable_membership(db, user):
        return "no_organisation"
    return None


def next_step(db: Session, user: User) -> str:
    """After a right password: sign in, ask for a code, or set two-step up first (when the policy requires it)."""
    if two_step.is_enrolled(db, user):
        return VERIFY
    if requires_two_step(db, get_policy(db), user):
        return ENROL
    return DONE


def device_label(request: Request) -> str:
    return device_info.describe(request.headers.get("user-agent"))


def new_session(db: Session, request: Request, response: Response, user: User) -> UserSession:
    session = session_service.start_session(db, user, get_policy(db).session_ttl, device_label=device_label(request),
                                            ip=audit_service.client_ip(request))
    set_session_cookies(response, user, session, db)
    return session


def complete_sign_in(db: Session, request: Request, response: Response, user: User,
                     method: str | None = None) -> None:
    """Start the session and record "auth.login", which also resets the account's failed-attempt count."""
    user.last_login_at = utcnow()
    session = new_session(db, request, response, user)
    details = {"device": session.device_label, **({"method": method} if method else {})}
    audit_service.record(db, "auth.login", actor=user, request=request, subject=user.email, details=details)
    db.commit()


def renew_this_device(db: Session, request: Request, response: Response, user: User) -> None:
    """After a password, email or two-step change: every other device is signed out, this one carries on."""
    session_service.revoke_all_sessions(db, user)
    new_session(db, request, response, user)
