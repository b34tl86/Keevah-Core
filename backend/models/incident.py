"""An outage the platform noticed: opened after two failed checks in a row, closed after two good ones."""
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        # At most one open incident per check and organisation (no organisation counts as one value).
        Index("uq_incidents_open", "key", text("coalesce(tenant_id, 0)"), unique=True,
              sqlite_where=text("closed_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), index=True)  # "telephony", "line:12", "backup", ...
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str] = mapped_column(Text, default="")
    opened_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    closed_at: Mapped[datetime | None] = mapped_column(index=True)
    down_sent: Mapped[bool] = mapped_column(default=False)
    recovered_sent: Mapped[bool] = mapped_column(default=False)
    last_reminded_at: Mapped[datetime | None]
    # While its "Resolved" is held back: when the check's good results were confirmed (the second good one in a row,
    # first the one that closed it). A failure clears it, and the hold starts again from the next confirmation.
    steady_since: Mapped[datetime | None]
