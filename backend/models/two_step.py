"""Two-step sign-in: the second steps a user has set up, their recovery codes, and sign-ins waiting for a code."""
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base, utcnow
from backend.models.user import User


class UserFactor(Base):
    """One second step for one user. Only "totp" (an authenticator app) exists today.

    A row without confirmed_at is a set-up in progress: it doesn't count until the user proves it works.
    """

    __tablename__ = "user_factors"
    __table_args__ = (UniqueConstraint("user_id", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    secret_enc: Mapped[str] = mapped_column(Text)  # Fernet-encrypted with DB_ENCRYPT_KEY
    confirmed_at: Mapped[datetime | None]
    last_used_step: Mapped[int | None]  # a code's time step can't be used twice
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class RecoveryCode(Base):
    """A one-time code for signing in without the authenticator app. Only a keyed digest is stored."""

    __tablename__ = "recovery_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), index=True)
    used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class LoginChallenge(Base):
    """A sign-in whose password was right but which still needs a code ("verify") or a set-up ("enrol").

    The browser holds a random token in an HttpOnly cookie; only its SHA-256 is stored here.
    No session or session token exists until the challenge is passed.
    """

    __tablename__ = "login_challenges"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    purpose: Mapped[str] = mapped_column(String(16))
    attempts: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime]

    user: Mapped[User] = relationship()
