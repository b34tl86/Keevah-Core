"""Short codes emailed to prove someone controls an address: a password reset, or a new email address.

Six digits, 15 minutes, five tries; one live code per user and purpose; a minute between requests.
Only a keyed digest is stored, so a leaked database doesn't reveal live codes.
"""
import secrets
from datetime import timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import User, VerificationCode
from backend.services.crypto import keyed_digest

PASSWORD_RESET = "password_reset"
EMAIL_CHANGE = "email_change"
TTL = timedelta(minutes=15)
MAX_ATTEMPTS = 5
COOLDOWN = timedelta(seconds=60)


class Cooldown(Exception):
    """A code was sent less than a minute ago."""


class CodeError(Exception):
    def __init__(self, reason: str):  # "invalid" | "expired" | "locked"
        super().__init__(reason)
        self.reason = reason


def _digest(user_id: int, purpose: str, code: str) -> str:
    return keyed_digest("verify", purpose, user_id, code.strip())


def issue(db: Session, user: User, purpose: str, *, target: str | None = None) -> str:
    """A new code replacing any earlier one. Raises Cooldown when asked again within a minute."""
    now = utcnow()
    db.execute(delete(VerificationCode).where(VerificationCode.expires_at < now))
    previous = db.scalar(select(VerificationCode).where(VerificationCode.user_id == user.id,
                                                        VerificationCode.purpose == purpose))
    if previous is not None:
        if previous.created_at > now - COOLDOWN:
            raise Cooldown
        db.delete(previous)
        db.flush()
    code = f"{secrets.randbelow(10 ** 6):06d}"
    db.add(VerificationCode(user_id=user.id, purpose=purpose, code_hash=_digest(user.id, purpose, code),
                            target=target, created_at=now, expires_at=now + TTL))
    return code


def verify(db: Session, user: User, purpose: str, code: str) -> VerificationCode:
    """The live code row if `code` matches; it is not spent, so the caller can still refuse (a weak password,
    say) without wasting it. A wrong code uses up an attempt: the caller must commit before raising."""
    row = db.scalar(select(VerificationCode).where(VerificationCode.user_id == user.id,
                                                   VerificationCode.purpose == purpose))
    if row is None:
        raise CodeError("invalid")
    if row.expires_at < utcnow():
        db.delete(row)
        raise CodeError("expired")
    if not secrets.compare_digest(row.code_hash, _digest(user.id, purpose, code)):
        attempts = db.execute(
            update(VerificationCode).where(VerificationCode.id == row.id)
            .values(attempts=VerificationCode.attempts + 1).returning(VerificationCode.attempts)
        ).scalar_one()
        if attempts >= MAX_ATTEMPTS:
            db.delete(row)
            raise CodeError("locked")
        raise CodeError("invalid")
    return row


def consume(db: Session, row: VerificationCode) -> None:
    db.delete(row)


def burn() -> None:
    """One wasted digest, so an unknown address takes as long as a known one."""
    _digest(0, PASSWORD_RESET, "000000")


def discard(db: Session, user: User, purpose: str) -> None:
    """Drop the live code, e.g. when its email couldn't be sent or the address was changed another way."""
    db.execute(delete(VerificationCode).where(VerificationCode.user_id == user.id, VerificationCode.purpose == purpose))
