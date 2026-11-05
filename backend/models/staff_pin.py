"""Dial-out PINs, one per person on an organisation's staff list. Kept apart from Tenant.staff_directory so a PIN's
hash is never sent with the call's settings or shown by the API. Keyed by the person's name, as the staff list is:
renaming someone removes their PIN."""
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class StaffPin(Base):
    __tablename__ = "staff_pins"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(50))
    pin_hash: Mapped[str] = mapped_column(Text)
    # Wrong PINs in the current hour; five lock the person's dial-out until locked_until.
    failures: Mapped[int] = mapped_column(default=0)
    window_started_at: Mapped[datetime | None] = mapped_column(default=None)
    locked_until: Mapped[datetime | None] = mapped_column(default=None)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
