import hashlib
import math
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.dependencies import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    authenticate_token,
    get_current_user,
    get_db,
)
from backend.middleware.csrf import CSRF_COOKIE, new_csrf_token
from backend.middleware.rate_limit import LOGIN_LIMIT, REFRESH_LIMIT, limiter
from backend.models import User, UserSession
from backend.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    MeResponse,
    SessionOut,
)
from backend.services import audit_service, local_time, session_service
from backend.services.auth_service import (
    burn_password_check,
    create_access_token,
    create_refresh_token,
    hash_password,
    verify_password,
)
from backend.services.security_policy import get_policy, require_strong_password

router = APIRouter()

REFRESH_COOKIE_PATH = "/auth"
INVALID_LOGIN = "Invalid email or password"


def _current_session(request: Request, db: Session) -> tuple[User, UserSession]:
    user, session, _payload = authenticate_token(db, request.cookies.get(ACCESS_COOKIE))
    return user, session


def _public_session_id(session_id: str) -> str:
    return hashlib.sha256(session_id.encode()).hexdigest()[:16]


def _refuse_if_locked(db: Session, request: Request, email: str, user: User | None) -> None:
    """Per-account lockout on top of the per-address limit, so many addresses can't brute-force one account.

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


def _login_failed(db: Session, request: Request, email: str, user: User | None, reason: str) -> HTTPException:
    audit_service.record(db, "auth.login_failed", request=request, outcome="failure", subject=email,
                         tenant_id=user.tenant_id if user else None, details={"reason": reason})
    db.commit()
    return HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_LOGIN)


def _set_session_cookies(response: Response, user: User, session: UserSession, db: Session) -> None:
    """Token and cookie lifetimes come from the sign-in security policy (access minutes, session days)."""
    policy = get_policy(db)
    claims = {"sub": str(user.id), "ver": user.session_version, "sid": session.id}
    secure = settings.is_production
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


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)


@router.post("/auth/login")
@limiter.limit(LOGIN_LIMIT)
def login(request: Request, body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    _refuse_if_locked(db, request, email, user)
    if user is None:
        burn_password_check(body.password)
        raise _login_failed(db, request, email, None, "unknown_account")
    if not verify_password(body.password, user.hashed_password):
        raise _login_failed(db, request, email, user, "wrong_password")
    if not user.is_active:
        raise _login_failed(db, request, email, user, "inactive_account")
    if user.tenant is not None and not user.tenant.is_active:
        raise _login_failed(db, request, email, user, "inactive_organisation")

    user.last_login_at = utcnow()
    session = session_service.start_session(db, user, get_policy(db).session_ttl)
    _set_session_cookies(response, user, session, db)
    audit_service.record(db, "auth.login", actor=user, request=request, subject=email)
    db.commit()
    return {"message": "Login successful", "redirect": "/"}


@router.post("/auth/refresh")
@limiter.limit(REFRESH_LIMIT)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    user, session, payload = authenticate_token(db, request.cookies.get(REFRESH_COOKIE), token_type="refresh")
    check = session_service.check_refresh(session, payload.get("jti"))
    if check is session_service.RefreshCheck.replay:
        # An old refresh token from this family was replayed: assume theft, end this device's session.
        session_service.end_session(db, session)
        db.commit()
        expired = JSONResponse({"detail": "Session expired"}, status_code=status.HTTP_401_UNAUTHORIZED)
        _clear_session_cookies(expired)
        return expired
    if check is session_service.RefreshCheck.current:
        session_service.rotate(session)
    # RefreshCheck.grace: a concurrent request already rotated; hand back the current token unchanged.
    _set_session_cookies(response, user, session, db)
    db.commit()
    return {"message": "Session refreshed"}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    """Ends this device's session only."""
    for cookie, token_type in ((ACCESS_COOKIE, "access"), (REFRESH_COOKIE, "refresh")):
        try:
            user, session, _payload = authenticate_token(db, request.cookies.get(cookie), token_type=token_type)
        except HTTPException:
            continue
        session_service.end_session(db, session)
        audit_service.record(db, "auth.logout", actor=user, request=request)
        db.commit()
        break
    _clear_session_cookies(response)
    return {"message": "Logged out"}


@router.post("/auth/password")
@limiter.limit(LOGIN_LIMIT)
def change_password(request: Request, body: ChangePasswordRequest, response: Response, db: Session = Depends(get_db)):
    """Change your own password. Needs the current one, so a borrowed session can't take the account over."""
    user, _session = _current_session(request, db)
    if not verify_password(body.current_password, user.hashed_password):
        audit_service.record(db, "auth.password_change_failed", actor=user, request=request, outcome="failure",
                             target_type="user", target_id=user.id)
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your current password is incorrect")
    require_strong_password(db, body.new_password, "new_password")
    user.hashed_password = hash_password(body.new_password)
    # Every other device is signed out; this one continues on a fresh session.
    session_service.revoke_all_sessions(db, user)
    _set_session_cookies(response, user, session_service.start_session(db, user, get_policy(db).session_ttl), db)
    audit_service.record(db, "auth.password_changed", actor=user, request=request, target_type="user",
                         target_id=user.id)
    db.commit()
    return {"message": "Password changed. Other devices have been signed out."}


@router.get("/auth/password-rules")
def password_rules(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The current rules, so password forms can show them before anything is submitted."""
    policy = get_policy(db)
    return {"min_length": policy.password_min_length, "require_mix": policy.password_require_mix}


@router.get("/auth/sessions", response_model=list[SessionOut])
def list_sessions(request: Request, db: Session = Depends(get_db)):
    user, current = _current_session(request, db)
    sessions = db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at >= utcnow())
                          .order_by(UserSession.last_used_at.desc()))
    return [SessionOut(id=_public_session_id(s.id), created_at=s.created_at, last_used_at=s.last_used_at,
                       current=s.id == current.id) for s in sessions]


@router.post("/auth/sessions/revoke-others")
def revoke_other_sessions(request: Request, db: Session = Depends(get_db)):
    user, current = _current_session(request, db)
    ended = db.execute(delete(UserSession).where(UserSession.user_id == user.id, UserSession.id != current.id)).rowcount
    audit_service.record(db, "auth.sessions_revoked", actor=user, request=request, details={"ended": ended})
    db.commit()
    return {"ended": ended}


@router.get("/auth/me", response_model=MeResponse)
def me(user: User = Depends(get_current_user)):
    # tenant_name lets every role (viewers can't read /api/tenants) show their organisation.
    return MeResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role.value,
        tenant_id=user.tenant_id,
        tenant_name=user.tenant.name if user.tenant is not None else None,
        time_zone=local_time.zone_name(user),
    )
