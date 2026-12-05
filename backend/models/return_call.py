"""Missed outbound calls from the phone system (#58), kept for 72 hours so a caller ringing back can be matched."""
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class OutboundCall(Base):
    """A call a colleague placed that nobody answered. Only missed calls are stored, so `answered` is always False."""
    __tablename__ = "outbound_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    extension: Mapped[str] = mapped_column(String(15))
    number_e164: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime]  # naive UTC, like every other column
    answered: Mapped[bool] = mapped_column(default=False)
    pbx_call_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    __table_args__ = (
        UniqueConstraint("tenant_id", "pbx_call_id"),
        Index("ix_outbound_calls_tenant_number_started", "tenant_id", "number_e164", "started_at"),
    )


class ReturnCallLink(Base):
    """How the link to the phone system's call events is doing, per organisation."""
    __tablename__ = "return_call_links"

    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    state: Mapped[str] = mapped_column(String(20))
    detail: Mapped[str | None] = mapped_column(String(300))
    last_event_at: Mapped[datetime | None]
    events_24h: Mapped[int] = mapped_column(default=0)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)
