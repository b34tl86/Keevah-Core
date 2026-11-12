"""Numbers an organisation blocks or always lets through (issue #35), and the platform-wide blocklist.

tenant_id None: the platform's list, kept by super admins, which blocks for every organisation. Only "block"
entries are kept there. `value` is the number as backend/services/call_blocking.py compares it (digits only; an
international number without its 00 or +, a local one with its leading 0); `label` is how it was typed, tidied.
"""
from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class CallBlockEntry(Base):
    __tablename__ = "call_block_entries"
    __table_args__ = (UniqueConstraint("tenant_id", "list", "kind", "value"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    list: Mapped[str] = mapped_column(String(8))  # "block" or "allow"
    kind: Mapped[str] = mapped_column(String(8))  # "number" or "prefix"
    value: Mapped[str] = mapped_column(String(20))
    label: Mapped[str] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(String(200), default=None)
    # "manual" (typed on the settings page), "call" (Block this number on a call) or "auto" (likely spam, auto-block).
    source: Mapped[str] = mapped_column(String(10), default="manual")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[str | None] = mapped_column(String(254), default=None)
    blocked_calls: Mapped[int] = mapped_column(default=0)
    last_blocked_at: Mapped[datetime | None] = mapped_column(default=None)
