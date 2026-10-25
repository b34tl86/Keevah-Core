"""Sign-ins between the password and the second step.

The browser gets a random token in an HttpOnly cookie, sent only to /auth/login...; the database keeps its
SHA-256, the purpose, an attempt count and an expiry. It is not a JWT and carries no session id, so it can't be
mistaken for a session token, and no session exists until the challenge is passed.
"""
import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import LoginChallenge, User

COOKIE = "login_challenge"
COOKIE_PATH = "/auth/login"
TTL = timedelta(minutes=10)
MAX_ATTEMPTS = 5
VERIFY = "verify"
ENROL = "enrol"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue(db: Session, user: User, purpose: str) -> str:
    """A new challenge; the user's earlier ones (and anyone's expired ones) are removed."""
    now = utcnow()
    db.execute(delete(LoginChallenge).where((LoginChallenge.user_id == user.id) | (LoginChallenge.expires_at < now)))
    token = secrets.token_urlsafe(32)
    db.add(LoginChallenge(user_id=user.id, token_hash=_hash(token), purpose=purpose, created_at=now,
                          expires_at=now + TTL))
    return token


def load(db: Session, token: str | None, purpose: str) -> LoginChallenge | None:
    if not token:
        return None
    challenge = db.scalar(select(LoginChallenge).where(LoginChallenge.token_hash == _hash(token)))
    if challenge is None or challenge.purpose != purpose or challenge.expires_at < utcnow():
        return None
    return challenge


def fail(db: Session, challenge: LoginChallenge) -> bool:
    """Count a wrong code. True when that was the last allowed attempt: the challenge is gone."""
    attempts = db.execute(
        update(LoginChallenge).where(LoginChallenge.id == challenge.id)
        .values(attempts=LoginChallenge.attempts + 1).returning(LoginChallenge.attempts)
    ).scalar_one()
    if attempts >= MAX_ATTEMPTS:
        db.delete(challenge)
        return True
    return False


def resolve(db: Session, challenge: LoginChallenge) -> None:
    db.delete(challenge)
