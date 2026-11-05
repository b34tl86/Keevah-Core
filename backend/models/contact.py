"""An organisation's contact list: the outside numbers its staff have had Keevah dial, and any an admin added."""
from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    number: Mapped[str] = mapped_column(String(16))  # E.164, +971…
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[str | None] = mapped_column(String(254), default=None)  # a staff name or an admin
    last_dialled_at: Mapped[datetime | None] = mapped_column(default=None)
    last_dialled_by: Mapped[str | None] = mapped_column(String(50), default=None)
    times_dialled: Mapped[int] = mapped_column(default=0)
