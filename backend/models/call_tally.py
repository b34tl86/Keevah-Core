"""Calls counted per organisation, local day and local hour. Kept after the calls themselves are purged."""
from datetime import date

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


class CallTally(Base):
    __tablename__ = "call_tallies"
    __table_args__ = (UniqueConstraint("tenant_id", "local_date", "hour"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    local_date: Mapped[date]
    hour: Mapped[int]  # 0-23, the organisation's local hour
    calls: Mapped[int] = mapped_column(default=0)
    completed: Mapped[int] = mapped_column(default=0)
    transferred: Mapped[int] = mapped_column(default=0)
    voicemail: Mapped[int] = mapped_column(default=0)
    abandoned: Mapped[int] = mapped_column(default=0)
    seconds: Mapped[int] = mapped_column(default=0)
    after_hours: Mapped[int] = mapped_column(default=0)  # calls that came while the office was closed
    rounded_minutes: Mapped[int] = mapped_column(default=0)  # each call rounded up to a whole minute, summed
    # Calls turned away by a blocklist (issue #35): counted here only, never in calls, minutes or usage.
    blocked: Mapped[int] = mapped_column(default=0, server_default="0")
