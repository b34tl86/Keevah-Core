import enum
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Enum, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base, utcnow
from backend.models.tenant import Tenant

if TYPE_CHECKING:
    from backend.models.two_step import UserFactor


class UserRole(str, enum.Enum):
    super_admin = "super_admin"
    admin = "admin"
    viewer = "viewer"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(32))  # international format, e.g. +971501234567
    role: Mapped[UserRole] = mapped_column(Enum(UserRole, native_enum=False, length=20))
    is_active: Mapped[bool] = mapped_column(default=True)
    # Bumped on password change / deactivation; tokens carrying an older value are rejected.
    session_version: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_login_at: Mapped[datetime | None]
    # An emailed link to choose their own password: when the latest went out (None once it's accepted, cancelled
    # or sent to an old address), and whether the invite needs sending again (its email couldn't be sent, or
    # their address changed since).
    invite_sent_at: Mapped[datetime | None]
    invite_failed: Mapped[bool] = mapped_column(default=False)

    tenant: Mapped[Tenant | None] = relationship()
    # Second sign-in steps (an authenticator app today). Load with selectinload when listing users.
    factors: Mapped[list["UserFactor"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)

    @property
    def two_step_enabled(self) -> bool:
        return any(f.confirmed_at is not None for f in self.factors)

    @property
    def invite_status(self) -> str | None:
        """"pending": invited and not yet accepted. "failed": the invite didn't reach them (its email couldn't
        be sent, or their address changed since), so it needs sending again. None: never invited, or the
        invite was accepted or cancelled."""
        if self.invite_failed:
            return "failed"
        return "pending" if self.invite_sent_at is not None else None
