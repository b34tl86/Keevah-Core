from collections.abc import Callable, Iterator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend.database import get_session, utcnow
from backend.models import User, UserRole, UserSession
from backend.services.auth_service import decode_token

ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"


class LoginRedirect(Exception):
    """Raised by page dependencies; main.py turns it into a redirect to /login."""

    def __init__(self, next_path: str = "/") -> None:
        self.next_path = next_path


class PageForbidden(Exception):
    """Raised by page dependencies; main.py renders the HTML 403 page."""


def get_db() -> Iterator[Session]:
    yield from get_session()


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")


def authenticate_token(db: Session, token: str | None, token_type: str = "access") -> tuple[User, UserSession, dict]:
    """Validate a session token: signature, expiry, user status, session_version and the device session."""
    if not token:
        raise _unauthorized()
    payload = decode_token(token, expected_type=token_type)
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError):
        raise _unauthorized() from None
    user = db.get(User, user_id)
    if user is None or not user.is_active or payload.get("ver") != user.session_version:
        raise _unauthorized()
    if user.tenant is not None and not user.tenant.is_active:
        raise _unauthorized()
    sid = payload.get("sid")
    session = db.get(UserSession, sid) if isinstance(sid, str) else None
    if session is None or session.user_id != user.id or session.expires_at < utcnow():
        raise _unauthorized()
    return user, session, payload


def user_from_token(db: Session, token: str | None, token_type: str = "access") -> User:
    return authenticate_token(db, token, token_type)[0]


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    return user_from_token(db, request.cookies.get(ACCESS_COOKIE))


def require_role(roles: list[str]) -> Callable[..., User]:
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role.value not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        return user

    return dependency


def get_page_user(request: Request, db: Session = Depends(get_db)) -> User:
    try:
        return get_current_user(request, db)
    except HTTPException:
        raise LoginRedirect(request.url.path) from None


def require_page_role(roles: list[str]) -> Callable[..., User]:
    def dependency(user: User = Depends(get_page_user)) -> User:
        if user.role.value not in roles:
            raise PageForbidden()
        return user

    return dependency


ALL_ROLES = [r.value for r in UserRole]
ADMIN_ROLES = [UserRole.super_admin.value, UserRole.admin.value]
SUPER_ADMIN_ONLY = [UserRole.super_admin.value]
