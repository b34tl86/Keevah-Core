"""Two-step sign-in for one user: set it up, check a code, turn it off.

Second steps are pluggable: VERIFIERS maps a method to a check, so another kind (a security key, say) is a new
entry plus its set-up, without touching the sign-in flow.
"""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from cryptography.fernet import InvalidToken
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import LoginChallenge, User, UserFactor
from backend.services import recovery_codes, totp
from backend.services.crypto import decrypt_value, encrypt_value

TOTP = "totp"
RECOVERY_CODE = "recovery_code"
METHODS = (TOTP, RECOVERY_CODE)


class AlreadyEnrolled(Exception):
    """Two-step sign-in is already on for this user."""


@dataclass(frozen=True)
class Status:
    enabled: bool
    enrolled_at: datetime | None
    recovery_codes_remaining: int


def _factor(db: Session, user: User, kind: str = TOTP) -> UserFactor | None:
    return db.scalar(select(UserFactor).where(UserFactor.user_id == user.id, UserFactor.kind == kind))


def _confirmed(db: Session, user: User) -> UserFactor | None:
    factor = _factor(db, user)
    return factor if factor is not None and factor.confirmed_at is not None else None


def is_enrolled(db: Session, user: User) -> bool:
    return _confirmed(db, user) is not None


def status(db: Session, user: User) -> Status:
    factor = _confirmed(db, user)
    return Status(enabled=factor is not None, enrolled_at=factor.confirmed_at if factor else None,
                  recovery_codes_remaining=recovery_codes.remaining(db, user) if factor else 0)


def begin_enrolment(db: Session, user: User) -> tuple[str, str]:
    """A new secret for the authenticator app, kept unconfirmed until a code proves it was scanned.

    Replaces any earlier unfinished set-up, never one that's confirmed: that has to be turned off first.
    Returns (secret, otpauth:// link)."""
    factor = _factor(db, user)
    if factor is not None and factor.confirmed_at is not None:
        raise AlreadyEnrolled
    secret = totp.new_secret()
    if factor is None:
        db.add(UserFactor(user_id=user.id, kind=TOTP, secret_enc=encrypt_value(secret)))
    else:
        factor.secret_enc, factor.confirmed_at, factor.last_used_step = encrypt_value(secret), None, None
    return secret, totp.provisioning_uri(secret, user.email)


def _secret(factor: UserFactor) -> str | None:
    try:
        return decrypt_value(factor.secret_enc)
    except InvalidToken:  # DB_ENCRYPT_KEY changed: fail closed, the admin reset is the way back
        return None


def _accept_step(db: Session, factor: UserFactor, step: int) -> bool:
    """Record the step as used, unless a parallel request got there first (each step works once)."""
    taken = db.execute(
        update(UserFactor)
        .where(UserFactor.id == factor.id,
               (UserFactor.last_used_step.is_(None)) | (UserFactor.last_used_step < step))
        .values(last_used_step=step)
        .execution_options(synchronize_session="fetch")
    ).rowcount
    return taken == 1


def _verify_totp(db: Session, factor: UserFactor | None, code: str) -> bool:
    secret = _secret(factor) if factor is not None else None
    if secret is None:
        return False
    step = totp.verify(secret, code, last_step=factor.last_used_step)
    return step is not None and _accept_step(db, factor, step)


def confirm_enrolment(db: Session, user: User, code: str) -> list[str] | None:
    """Turn two-step on if `code` matches the set-up in progress. Returns new recovery codes, or None."""
    factor = _factor(db, user)
    if factor is None or factor.confirmed_at is not None or not _verify_totp(db, factor, code):
        return None
    factor.confirmed_at = utcnow()
    return recovery_codes.generate(db, user)


VERIFIERS: dict[str, Callable[[Session, User, str], bool]] = {
    TOTP: lambda db, user, code: _verify_totp(db, _confirmed(db, user), code),
    RECOVERY_CODE: lambda db, user, code: is_enrolled(db, user) and recovery_codes.redeem(db, user, code),
}


def verify(db: Session, user: User, method: str, code: str) -> bool:
    """Check a second-step code for an enrolled user."""
    check = VERIFIERS.get(method)
    return check is not None and check(db, user, code)


def disable(db: Session, user: User) -> None:
    """Remove every second step and recovery code (turned off by the user, or reset by an administrator)."""
    db.execute(delete(UserFactor).where(UserFactor.user_id == user.id))
    db.execute(delete(LoginChallenge).where(LoginChallenge.user_id == user.id))
    recovery_codes.delete_all(db, user)
    db.expire(user, ["factors"])


reset = disable  # an administrator's reset does the same, plus signing the user out (the caller does that)
