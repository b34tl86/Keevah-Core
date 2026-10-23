import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.dependencies import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    get_current_user,
    get_db,
    user_from_token,
)
from backend.middleware.csrf import CSRF_COOKIE, new_csrf_token
from backend.middleware.rate_limit import LOGIN_LIMIT, REFRESH_LIMIT, limiter
from backend.models import User
from backend.schemas.auth import LoginRequest
from backend.services.auth_service import (
    ACCESS_TOKEN_TTL,
    REFRESH_TOKEN_TTL,
    burn_password_check,
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from backend.web import templates

router = APIRouter()

REFRESH_COOKIE_PATH = "/auth"
INVALID_LOGIN = "Invalid email or password"


def _issue_session(response: Response, user: User) -> None:
    """Rotate the refresh token and set all three session cookies."""
    jti = secrets.token_hex(16)
    user.refresh_jti = jti
    claims = {"sub": str(user.id), "ver": user.session_version}
    secure = settings.is_production
    response.set_cookie(
        ACCESS_COOKIE, create_access_token(claims), max_age=int(ACCESS_TOKEN_TTL.total_seconds()),
        httponly=True, secure=secure, samesite="strict", path="/",
    )
    response.set_cookie(
        REFRESH_COOKIE, create_refresh_token({**claims, "jti": jti}),
        max_age=int(REFRESH_TOKEN_TTL.total_seconds()),
        httponly=True, secure=secure, samesite="strict", path=REFRESH_COOKIE_PATH,
    )
    response.set_cookie(CSRF_COOKIE, new_csrf_token(), httponly=False, secure=secure, samesite="strict", path="/")


def _clear_session(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)


def _revoke_all_sessions(user: User) -> None:
    user.session_version += 1
    user.refresh_jti = None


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
    _issue_session(response, user)
    db.commit()
    return {"message": "Login successful", "redirect": "/"}


@router.post("/auth/refresh")
@limiter.limit(REFRESH_LIMIT)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(REFRESH_COOKIE)
    user = user_from_token(db, token, token_type="refresh")
    jti = decode_token(token, expected_type="refresh").get("jti")
    if not jti or not user.refresh_jti or not secrets.compare_digest(jti, user.refresh_jti):
        # A rotated-out refresh token was replayed: assume theft, kill every session.
        _revoke_all_sessions(user)
        db.commit()
        expired = JSONResponse({"detail": "Session expired"}, status_code=status.HTTP_401_UNAUTHORIZED)
        _clear_session(expired)
        return expired
    _issue_session(response, user)
    db.commit()
    return {"message": "Session refreshed"}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    for cookie, token_type in ((ACCESS_COOKIE, "access"), (REFRESH_COOKIE, "refresh")):
        try:
            user = user_from_token(db, request.cookies.get(cookie), token_type=token_type)
        except HTTPException:
            continue
        _revoke_all_sessions(user)
        db.commit()
        break
    _clear_session(response)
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
