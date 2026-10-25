"""One-time recovery codes: a way in when the authenticator app isn't to hand. Ten at a time, each works once."""
import secrets

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import RecoveryCode, User
from backend.services.crypto import keyed_digest

COUNT = 10
# No 0/O, 1/I/L: easy to read back from paper.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
LENGTH = 10  # about 50 bits each


def normalise(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def _digest(user: User, code: str) -> str:
    return keyed_digest("recovery", user.id, normalise(code))


def generate(db: Session, user: User) -> list[str]:
    """Replace the user's codes with a fresh set and return them, formatted XXXXX-XXXXX. Shown once only."""
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    codes = ["".join(secrets.choice(ALPHABET) for _ in range(LENGTH)) for _ in range(COUNT)]
    db.add_all(RecoveryCode(user_id=user.id, code_hash=_digest(user, c)) for c in codes)
    return [f"{c[:5]}-{c[5:]}" for c in codes]


def redeem(db: Session, user: User, code: str) -> bool:
    """Spend a code. A conditional update, so two requests can't spend the same code."""
    if len(normalise(code)) != LENGTH:
        return False
    spent = db.execute(
        update(RecoveryCode)
        .where(RecoveryCode.user_id == user.id, RecoveryCode.code_hash == _digest(user, code),
               RecoveryCode.used_at.is_(None))
        .values(used_at=utcnow())
    ).rowcount
    return spent == 1


def remaining(db: Session, user: User) -> int:
    return db.scalar(select(func.count()).select_from(RecoveryCode)
                     .where(RecoveryCode.user_id == user.id, RecoveryCode.used_at.is_(None))) or 0


def delete_all(db: Session, user: User) -> None:
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
