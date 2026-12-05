"""One person in one organisation: their role there, three switches, on or off, and the invite.

Owners and Admins always have every switch on; the switches limit Managers and Staff. A membership whose
accepted_at is None is an invite not yet accepted, and isn't usable.
"""
import enum
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from sqlalchemy import JSON, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base, utcnow
from backend.models.role import Role
from backend.models.tenant import Tenant

if TYPE_CHECKING:
    from backend.models.user import User
    from backend.permissions import Access


class MemberRole(str, enum.Enum):
    owner = "owner"
    admin = "admin"
    manager = "manager"
    staff = "staff"


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "tenant_id", name="uq_memberships_user_tenant"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    # What they may do here is their role row's (role_id). role is the old built-in name, kept in step for older
    # readers while the switch to role rows settles: Receptionist and custom roles read "staff" there.
    role: Mapped[MemberRole] = mapped_column(Enum(MemberRole, native_enum=False, length=20))
    role_id: Mapped[int | None] = mapped_column(ForeignKey("roles.id"), index=True)
    extension: Mapped[str | None] = mapped_column(String(15))  # their own phone here, for Take call
    # The switches (Manager and Staff; Owner and Admin are always full access).
    can_read_transcripts: Mapped[bool] = mapped_column(default=True)
    can_export: Mapped[bool] = mapped_column(default=False)
    departments: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)  # None: every department
    # What this one person holds beyond their role (permissions.PERSON_GRANTABLE), sorted names. Always [] for
    # Owners and Admins, who hold everything already.
    extra_caps: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    is_active: Mapped[bool] = mapped_column(default=True)  # switched off in THIS organisation only
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))  # who invited
    updated_at: Mapped[datetime | None]
    # The invite. accepted_at None: invited, not yet usable.
    accepted_at: Mapped[datetime | None]
    invite_sent_at: Mapped[datetime | None]
    invite_failed: Mapped[bool] = mapped_column(default=False)

    user: Mapped["User"] = relationship(foreign_keys=[user_id], back_populates="memberships")
    tenant: Mapped[Tenant] = relationship()
    role_ref: Mapped[Role | None] = relationship(lazy="joined")

    @property
    def access(self) -> "Access":
        """The stored switches as they are, departments as a frozenset, extras as Caps (only PERSON_GRANTABLE
        ones: a name this version doesn't know, or one that can't be an extra, is dropped). Never raises, never
        normalises."""
        from backend.permissions import PERSON_GRANTABLE, Access, parse_caps

        return Access(self.can_read_transcripts, self.can_export,
                      None if self.departments is None else frozenset(self.departments),
                      parse_caps(self.extra_caps) & frozenset(PERSON_GRANTABLE))

    @property
    def invite_status(self) -> Literal["pending", "failed"] | None:
        """"failed": the invite didn't reach them and needs sending again. "pending": invited, not yet accepted.
        None: accepted."""
        if self.invite_failed:
            return "failed"
        return "pending" if self.accepted_at is None else None
