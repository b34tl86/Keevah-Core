from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend.database import get_session, utcnow
from backend.models import User, UserRole, UserSession
from backend.permissions import Cap, legacy_role
from backend.schemas.common import Blankable
from backend.services.auth_service import decode_token
from backend.services.scope import (
    ORG_NOT_FOUND,
    OrgScope,
    has_usable_membership,
    resolve_scope,
)

ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"


def get_db() -> Iterator[Session]:
    yield from get_session()


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")


def authenticate_token(db: Session, token: str | None, token_type: str = "access") -> tuple[User, UserSession, dict]:
    """Validate a session token: signature, expiry, user status, session_version and the device session. A member
    also needs a usable membership somewhere (on, accepted, in an organisation that is on); which organisation a
    request is for is the scope's business, request by request."""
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
    if not (user.is_super_admin or has_usable_membership(db, user)):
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


def _forbidden() -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")


def named_tenant_id(request: Request) -> int | None:
    """The organisation a request names: {tenant_id} in its path, else ?tenant_id=. Blank names none."""
    raw = request.path_params.get("tenant_id", request.query_params.get("tenant_id"))
    if raw is None or not str(raw).strip():
        return None
    try:
        return int(raw)
    except ValueError:
        raise HTTPException(status_code=422, detail="tenant_id must be a number") from None


def require_role(roles: list[str]) -> Callable[..., User]:
    """DEPRECATED: a compatibility shim until each route moves onto org_scope or platform_operator
    (tests/test_no_legacy_guards.py counts what's left).

    Operators pass when "super_admin" is listed. A member is refused a list without an organisation role, with no
    scope resolved; otherwise the scope is resolved for the organisation the request names (or their only one), and
    they pass when their role there maps (legacy_role) to a listed one: Owners and Admins as "admin", Managers and
    Staff as "viewer". So naming an organisation they can't use answers 404.

    The routes behind this guard still serve the account's own organisation (user.tenant_id), whatever was named. So
    a member passes only when the scope is that organisation: any other one, even one they belong to, answers 404,
    and so does an account with no organisation of its own (the old routes would read "tenant_id IS NULL")."""
    member_roles = {UserRole.admin.value, UserRole.viewer.value} & set(roles)

    def dependency(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
        request.state.user_id = user.id  # per-person rate limits
        if user.is_super_admin:
            if UserRole.super_admin.value not in roles:
                raise _forbidden()
            return user
        if not member_roles:
            raise _forbidden()
        scope = resolve_scope(db, user, named_tenant_id(request))
        if user.tenant_id is None or scope.tenant_id != user.tenant_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ORG_NOT_FOUND)
        if legacy_role(scope.role) not in member_roles:
            raise _forbidden()
        return user

    return dependency


def org_scope(*caps: Cap, any_of: tuple[Cap, ...] = (), allow_platform: bool = False) -> Callable[..., OrgScope]:
    """The organisation this request is for and what the person may do there. tenant_id binds to the path when the
    route has {tenant_id}, otherwise to the query. Checks every capability given, and one of any_of when it is set."""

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
        if any_of and not any(scope.can(cap) for cap in any_of):
            scope.require(any_of[0])  # the refusal, as for a single capability
        return scope

    return dependency


def platform_operator(user: User = Depends(get_current_user)) -> User:
    if not user.is_super_admin:
        raise _forbidden()
    return user


# The old roles, spelt out: UserRole also has member, whose access comes from memberships, never from these lists.
ALL_ROLES = [UserRole.super_admin.value, UserRole.admin.value, UserRole.viewer.value]
ADMIN_ROLES = [UserRole.super_admin.value, UserRole.admin.value]
SUPER_ADMIN_ONLY = [UserRole.super_admin.value]
