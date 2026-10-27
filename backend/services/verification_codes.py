"""Short codes emailed to prove someone controls an address: a password reset, or a new email address. And
links emailed for the same reason: an invite to choose your own password.

Codes: six digits, 15 minutes, five tries. Links: a long random token, a set lifetime, no try limit (it can't
be guessed, and a limit would let anyone who knows a user id spoil someone's link). Either way one live code
per user and purpose, a minute between requests, and only a keyed digest is stored, so a leaked database
doesn't reveal live codes or links.
"""
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import User, VerificationCode
from backend.services.crypto import keyed_digest

PASSWORD_RESET = "password_reset"
EMAIL_CHANGE = "email_change"
INVITE = "invite"
TTL = timedelta(minutes=15)
INVITE_TTL = timedelta(hours=72)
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


def _link_digest(user_id: int, purpose: str, secret: str) -> str:
    return keyed_digest("link", purpose, user_id, secret)


def _make_room(db: Session, user: User, purpose: str) -> datetime:
    """Clear the way for a new code or link: drops this one's predecessor (and any expired rows). Raises
    Cooldown when the predecessor is less than a minute old. Returns now."""
    now = utcnow()
    db.execute(delete(VerificationCode).where(VerificationCode.expires_at < now))
    previous = db.scalar(select(VerificationCode).where(VerificationCode.user_id == user.id,
                                                        VerificationCode.purpose == purpose))
    if previous is not None:
        if previous.created_at > now - COOLDOWN:
            raise Cooldown
        db.delete(previous)
        db.flush()
    return now


def issue(db: Session, user: User, purpose: str, *, target: str | None = None) -> str:
    """A new code replacing any earlier one. Raises Cooldown when asked again within a minute."""
    now = _make_room(db, user, purpose)
    code = f"{secrets.randbelow(10 ** 6):06d}"
    db.add(VerificationCode(user_id=user.id, purpose=purpose, code_hash=_digest(user.id, purpose, code),
                            target=target, created_at=now, expires_at=now + TTL))
    return code


def issue_link(db: Session, user: User, purpose: str, ttl: timedelta, *, target: str | None = None) -> str:
    """A token for an emailed link, "<user id>.<secret>", replacing any earlier one. Raises Cooldown when asked
    again within a minute. The token is returned once, to be emailed; only its keyed digest is kept. `target`: what
    the link is for, e.g. the organisation (its id) an invite joins."""
    now = _make_room(db, user, purpose)
    secret = secrets.token_urlsafe(32)
    db.add(VerificationCode(user_id=user.id, purpose=purpose, code_hash=_link_digest(user.id, purpose, secret),
                            target=target, created_at=now, expires_at=now + ttl))
    return f"{user.id}.{secret}"


def verify_link(db: Session, token: str, purpose: str) -> tuple[User, VerificationCode]:
    """The person and live row a link's token belongs to. Raises CodeError("invalid") for a malformed, wrong,
    spent or cancelled token, and CodeError("expired") for the right token too late (the row is deleted: the
    caller commits). Not spent here, so the caller can still refuse (a weak password, say) without wasting it."""
    user_part, _, secret = token.partition(".")
    # The person number is written as issued: "07.…" would otherwise digest like "7.…" and be a second spelling.
    well_formed = (user_part.isascii() and user_part.isdigit() and len(user_part) <= 18 and bool(secret)
                   and (user_part == "0" or not user_part.startswith("0")))
    user_id = int(user_part) if well_formed else 0
    row = None
    if well_formed:
        row = db.scalar(select(VerificationCode).where(VerificationCode.user_id == user_id,
                                                       VerificationCode.purpose == purpose))
    offered = _link_digest(user_id, purpose, secret)  # always computed, so a missing row takes as long
    if row is None or not secrets.compare_digest(row.code_hash, offered):
        raise CodeError("invalid")
    if row.expires_at < utcnow():
        db.delete(row)
        raise CodeError("expired")
    user = db.get(User, row.user_id)
    if user is None:
        raise CodeError("invalid")
    return user, row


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


def spend(db: Session, row: VerificationCode) -> bool:
    """Spend a live code or link in one statement: True for the one caller whose delete removed it, False for
    anyone else who found it live at the same moment. Use it before acting, so a single-use link works once even
    when two requests race."""
    return bool(db.execute(delete(VerificationCode).where(VerificationCode.id == row.id)).rowcount)


def burn() -> None:
    """One wasted digest, so an unknown address takes as long as a known one."""
    _digest(0, PASSWORD_RESET, "000000")


def discard(db: Session, user: User, purpose: str) -> None:
    """Drop the live code, e.g. when its email couldn't be sent or the address was changed another way."""
    db.execute(delete(VerificationCode).where(VerificationCode.user_id == user.id, VerificationCode.purpose == purpose))


def _drop_invite(db: Session, user: User) -> None:
    discard(db, user, INVITE)
    user.invite_sent_at = None
    user.invite_failed = False


def cancel_invite(db: Session, user: User) -> None:
    """Their password was set another way (by an admin, or a reset): an invite link already emailed must stop
    working, they no longer show as invited, and they no longer need a password. Their membership follows
    (accepted), in the caller's commit."""
    from backend.services.memberships import mirror_legacy_user

    _drop_invite(db, user)
    user.needs_password = False
    mirror_legacy_user(db, user)


def withdraw_invite(db: Session, user: User) -> None:
    """An invite link already emailed stops working (cancel_invite), though they still need one: their address
    changed (it went to the old one), or they were switched off (switching them on again within its 72 hours mustn't
    bring it back). Someone still invited then shows as "failed", ready for a new one to be sent. Their membership
    follows (still pending, and failed), in the caller's commit."""
    from backend.services.memberships import mirror_legacy_user

    invited = user.invite_status is not None
    _drop_invite(db, user)
    user.invite_failed = invited
    mirror_legacy_user(db, user)
