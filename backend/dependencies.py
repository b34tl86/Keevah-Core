from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend.database import get_session, utcnow
from backend.models import User, UserRole, UserSession
from backend.permissions import Cap
from backend.schemas.common import Blankable
from backend.services.auth_service import decode_token
from backend.services.scope import OrgScope, resolve_scope

ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"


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


def get_current_session(request: Request, db: Session = Depends(get_db)) -> tuple[User, UserSession]:
    """The signed-in user and this device's session (for "this browser" on My account)."""
    user, session, _payload = authenticate_token(db, request.cookies.get(ACCESS_COOKIE))
    return user, session


def require_role(roles: list[str]) -> Callable[..., User]:
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role.value not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        return user

    return dependency


def org_scope(*caps: Cap, allow_platform: bool = False) -> Callable[..., OrgScope]:
    """The organisation this request is for and what the person may do there. tenant_id binds to the path when the
    route has {tenant_id}, otherwise to the query. Checks every capability given."""

    def dependency(
        request: Request,
        tenant_id: Annotated[int | None, Blankable] = None,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> OrgScope:
        request.state.user_id = user.id  # per-person rate limits
        scope = resolve_scope(db, user, tenant_id, allow_platform=allow_platform)
        for cap in caps:
            scope.require(cap)
        return scope

    return dependency


def platform_operator(user: User = Depends(get_current_user)) -> User:
    if not user.is_super_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
    return user


# The old roles, spelt out: UserRole also has member, whose access comes from memberships, never from these lists.
ALL_ROLES = [UserRole.super_admin.value, UserRole.admin.value, UserRole.viewer.value]
ADMIN_ROLES = [UserRole.super_admin.value, UserRole.admin.value]
SUPER_ADMIN_ONLY = [UserRole.super_admin.value]
