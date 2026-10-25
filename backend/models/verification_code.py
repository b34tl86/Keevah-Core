from datetime import datetime

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class VerificationCode(Base):
    """A short code emailed to prove someone controls an address: a password reset or a new email address. Or
    the token of an emailed link: an invite to choose a password.

    At most one live code per user and purpose. Only a keyed digest of the code or token is stored.
    """

    __tablename__ = "verification_codes"
    __table_args__ = (Index("ix_verification_codes_user_purpose", "user_id", "purpose"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(24))  # "password_reset" | "email_change" | "invite"
    code_hash: Mapped[str] = mapped_column(String(64))
    target: Mapped[str | None] = mapped_column(String(254))  # the new address, for an email change
    attempts: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime]
