"""Per-device sessions with rotating refresh tokens.

Each sign-in is a token family (UserSession). Refresh rotates its jti. The previous jti stays
valid for REUSE_GRACE so concurrent refreshes (two tabs, sleep/wake) don't look like theft;
any older jti is a replay and revokes that family only.
"""
import hashlib
import secrets
from datetime import timedelta
from enum import Enum

from sqlalchemy import delete
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import LoginChallenge, User, UserSession
from backend.services.auth_service import REFRESH_TOKEN_TTL

REUSE_GRACE = timedelta(seconds=30)


class RefreshCheck(Enum):
    current = "current"
    grace = "grace"
    replay = "replay"


def _token_id() -> str:
    return secrets.token_hex(16)


def start_session(db: Session, user: User, ttl: timedelta = REFRESH_TOKEN_TTL, *,
                  device_label: str | None = None, ip: str | None = None) -> UserSession:
    """`ttl` is how long this device stays signed in: the security policy's session days."""
    now = utcnow()
    db.execute(delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at < now))
    session = UserSession(id=_token_id(), user_id=user.id, current_jti=_token_id(),
                          expires_at=now + ttl, created_at=now, last_used_at=now, device_label=device_label, ip=ip)
    db.add(session)
    return session


def public_id(session_id: str) -> str:
    """A one-way digest of a session id: lets the UI name a device without exposing the real id."""
    return hashlib.sha256(session_id.encode()).hexdigest()[:16]


def check_refresh(session: UserSession, jti: str | None) -> RefreshCheck:
    if jti and secrets.compare_digest(jti, session.current_jti):
        return RefreshCheck.current
    if (jti and session.previous_jti and session.previous_valid_until
            and secrets.compare_digest(jti, session.previous_jti) and utcnow() <= session.previous_valid_until):
        return RefreshCheck.grace
    return RefreshCheck.replay


def rotate(session: UserSession) -> None:
    now = utcnow()
    session.previous_jti = session.current_jti
    session.previous_valid_until = now + REUSE_GRACE
    session.current_jti = _token_id()
    session.last_used_at = now


def end_session(db: Session, session: UserSession) -> None:
    db.delete(session)


def revoke_all_sessions(db: Session, user: User) -> None:
    """Password change, deactivation: every token the user holds stops working immediately, and so does any
    sign-in still waiting for its second step (it was started under the old password or two-step set-up)."""
    user.session_version += 1
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    db.execute(delete(LoginChallenge).where(LoginChallenge.user_id == user.id))
