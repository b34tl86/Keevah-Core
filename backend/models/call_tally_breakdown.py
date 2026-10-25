"""Calls counted per organisation, local day and one label (an intent or a department). Kept after calls are purged."""
from datetime import date

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


class CallTallyBreakdown(Base):
    __tablename__ = "call_tally_breakdowns"
    __table_args__ = (UniqueConstraint("tenant_id", "local_date", "kind", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    local_date: Mapped[date]
    kind: Mapped[str] = mapped_column(index=True)  # "intent" or "department"
    key: Mapped[str]  # the intent as detected ("none" when absent), or the department name
    calls: Mapped[int] = mapped_column(default=0)
