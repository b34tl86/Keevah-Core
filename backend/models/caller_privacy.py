"""Numbers whose calls Keevah doesn't transcribe or summarise (issue #37: Don't record or transcribe this number).

Only a keyed hash of the number is kept (services/caller_data.py opt_out_hash), never the number itself: the list
says nothing about who asked until someone types their number again.
"""
from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class CallerOptOut(Base):
    __tablename__ = "caller_opt_outs"
    __table_args__ = (UniqueConstraint("tenant_id", "number_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    number_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[str | None] = mapped_column(String(254), default=None)
