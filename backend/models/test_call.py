"""A test call from Setup: Keevah rings a number through the organisation's own phone line (services/test_calls.py)."""
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow

# checking -> ringing -> answered -> talking -> finished; or no_answer / failed (with a plain detail).
ACTIVE_STATUSES = ("checking", "ringing", "answered", "talking")
DONE_STATUSES = ("finished", "no_answer", "failed")


class TestCall(Base):
    __tablename__ = "test_calls"
    __test__ = False  # a model, not a pytest test class
    __table_args__ = (
        # One test at a time per organisation, even when two requests arrive at the same moment.
        Index("uq_test_calls_active", "tenant_id", unique=True,
              sqlite_where=text("status IN ('checking', 'ringing', 'answered', 'talking')")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    requested_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    target: Mapped[str] = mapped_column(String(21))  # the number or extension dialled: "+" and 2-20 digits
    # SHA-256 of the one-off token the call carries in KEEVAH_TEST; the token itself is never stored.
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(16), default="checking")
    detail: Mapped[str | None] = mapped_column(String(300))
    # The telephony service's id for the call, once it has claimed the token; the call record has the same one.
    call_uuid: Mapped[str | None] = mapped_column(String(36), unique=True, index=True)
    call_log_id: Mapped[int | None] = mapped_column(ForeignKey("call_logs.id", ondelete="SET NULL"))
    # None: the receptionist answers (Setup's test call). "waiting_audio": the waiting audio plays instead (for
    # `department`, or the organisation's when None), then the call hangs up; it makes no call record.
    purpose: Mapped[str | None] = mapped_column(String(16), default=None)
    department: Mapped[str | None] = mapped_column(String(50), default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
