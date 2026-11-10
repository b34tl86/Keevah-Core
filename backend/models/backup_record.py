"""What Keevah knows about one backup archive in one location: who made it and why, its label, whether it's kept out
of retention, what it holds and its checksum.

Keyed by the archive's name and the location's description (`targets.describe`): the same file name in two places
is two records. An archive with no record (made before records existed, or listed after a restore) is shown as a
scheduled backup with no label.
"""
from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class BackupRecord(Base):
    __tablename__ = "backup_records"
    __table_args__ = (UniqueConstraint("name", "location", name="uq_backup_records_name_location"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), index=True)
    location: Mapped[str] = mapped_column(String(600))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    # "nightly", "start-up", "requested" (Back up now), "update" or "command line": as in the run history.
    trigger: Mapped[str] = mapped_column(String(20), default="nightly")
    label: Mapped[str | None] = mapped_column(String(120))
    requested_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    requested_by_name: Mapped[str | None] = mapped_column(String(254))  # kept if the account goes
    # "everything", or "organisation" for a backup of one organisation (no foreign key: it outlives it).
    scope: Mapped[str] = mapped_column(String(20), default="everything")
    tenant_id: Mapped[int | None] = mapped_column()
    tenant_name: Mapped[str | None] = mapped_column(String(200))
    size_bytes: Mapped[int | None] = mapped_column()
    sha256: Mapped[str | None] = mapped_column(String(64))
    # Kept out of retention until unpinned.
    kept: Mapped[bool] = mapped_column(default=False)
    kept_at: Mapped[datetime | None] = mapped_column()
    kept_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
