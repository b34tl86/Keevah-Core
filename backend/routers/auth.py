from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import select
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
from backend.schemas.auth import LoginRequest
from backend.services import session_service
from backend.services.auth_service import (
    ACCESS_TOKEN_TTL,
    REFRESH_TOKEN_TTL,
    burn_password_check,
    create_access_token,
    create_refresh_token,
    verify_password,
)
from backend.web import templates

router = APIRouter()

REFRESH_COOKIE_PATH = "/auth"
INVALID_LOGIN = "Invalid email or password"


def _set_session_cookies(response: Response, user: User, session: UserSession) -> None:
    claims = {"sub": str(user.id), "ver": user.session_version, "sid": session.id}
    secure = settings.is_production
    response.set_cookie(
        ACCESS_COOKIE, create_access_token(claims), max_age=int(ACCESS_TOKEN_TTL.total_seconds()),
        httponly=True, secure=secure, samesite="strict", path="/",
    )
    response.set_cookie(
        REFRESH_COOKIE, create_refresh_token({**claims, "jti": session.current_jti}),
        max_age=int(REFRESH_TOKEN_TTL.total_seconds()),
        httponly=True, secure=secure, samesite="strict", path=REFRESH_COOKIE_PATH,
    )
    response.set_cookie(CSRF_COOKIE, new_csrf_token(), httponly=False, secure=secure, samesite="strict", path="/")


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)


@router.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html")


@router.post("/auth/login")
@limiter.limit(LOGIN_LIMIT)
def login(request: Request, body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if user is None:
        burn_password_check(body.password)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_LOGIN)
    if not verify_password(body.password, user.hashed_password) or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_LOGIN)
    if user.tenant is not None and not user.tenant.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_LOGIN)

    user.last_login_at = utcnow()
    session = session_service.start_session(db, user)
    _set_session_cookies(response, user, session)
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
    _set_session_cookies(response, user, session)
    db.commit()
    return {"message": "Session refreshed"}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    """Ends this device's session only."""
    for cookie, token_type in ((ACCESS_COOKIE, "access"), (REFRESH_COOKIE, "refresh")):
        try:
            _user, session, _payload = authenticate_token(db, request.cookies.get(cookie), token_type=token_type)
        except HTTPException:
            continue
        session_service.end_session(db, session)
        db.commit()
        break
    _clear_session_cookies(response)
    return {"message": "Logged out"}


@router.get("/auth/me")
def me(user: User = Depends(get_current_user)):
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role.value,
        "tenant_id": user.tenant_id,
    }
