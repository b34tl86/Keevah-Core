"""A report download prepared in the background (#49): who asked, for what, and the file once it's built.

It belongs to the organisation, the person who asked and their membership there, and goes when any of those goes.
membership_id is None only for an operator. The file lives in the private report-exports folder, never in a backup.
"""
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow
from backend.models.types import EncryptedText


class ReportExport(Base):
    """A download prepared in the background (#49): who asked, for what, and the file once it's built."""
    __tablename__ = "report_exports"
    __table_args__ = (
        Index("ix_report_exports_queue", "status", "created_at"),
        Index("ix_report_exports_owner", "tenant_id", "user_id", "created_at"),
        # The same request while one is waiting or being built is one row (S9).
        Index("ux_report_exports_waiting", "tenant_id", "user_id", "request_hash", unique=True,
              sqlite_where=text("status IN ('pending', 'running')")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(String(22), unique=True)  # secrets.token_urlsafe(16)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    membership_id: Mapped[int | None] = mapped_column(ForeignKey("memberships.id", ondelete="CASCADE"))  # None: operator
    report_key: Mapped[str] = mapped_column(String(40))
    template_id: Mapped[int | None] = mapped_column(default=None)  # no FK: a template download rebuilds through it at run time
    fmt: Mapped[str] = mapped_column(String(4))
    request_json: Mapped[str] = mapped_column(EncryptedText)  # the ReportRequest: organisation and dates pinned
    request_hash: Mapped[str] = mapped_column(String(64))  # keyed digest, so identical requests can be found
    fingerprint: Mapped[str] = mapped_column(String(64))  # scope_fingerprint when it was asked for
    mask_forced: Mapped[bool] = mapped_column(default=False)
    period_start: Mapped[datetime]  # UTC start of the first day covered (retention, decision 4)
    status: Mapped[str] = mapped_column(String(8), default="pending")  # pending|running|ready|failed|expired
    attempts: Mapped[int] = mapped_column(default=0)
    epoch: Mapped[int] = mapped_column(default=0)  # Tenant.report_epoch when the build began
    counted_rows: Mapped[int] = mapped_column(default=0)
    rows: Mapped[int | None] = mapped_column(default=None)
    truncated: Mapped[bool] = mapped_column(default=False)
    file_name: Mapped[str | None] = mapped_column(String(40), default=None)  # random; never a report or template name
    size_bytes: Mapped[int | None] = mapped_column(default=None)
    error: Mapped[str | None] = mapped_column(String(200), default=None)  # plain words for the Downloads list
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)
    expires_at: Mapped[datetime | None] = mapped_column(default=None)
