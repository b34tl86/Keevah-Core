"""An organisation's contact list: the outside numbers its staff have had Keevah dial, any an admin added, and callers
who gave their name on a call (issue #41)."""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow

# Where a contact came from: an admin added it, staff dialled it, or a caller gave their name on a call.
SOURCE_ADMIN, SOURCE_DIAL_OUT, SOURCE_CALL = "admin", "dial_out", "call"


class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    number: Mapped[str] = mapped_column(String(16))  # E.164, +971…
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[str | None] = mapped_column(String(254), default=None)  # a staff name or an admin
    last_dialled_at: Mapped[datetime | None] = mapped_column(default=None)
    last_dialled_by: Mapped[str | None] = mapped_column(String(50), default=None)
    times_dialled: Mapped[int] = mapped_column(default=0)
    source: Mapped[str] = mapped_column(String(10), default=SOURCE_ADMIN, server_default=SOURCE_ADMIN)
    # Calls from this number (or one merged into it) since it was saved, for recognising returning callers.
    last_called_at: Mapped[datetime | None] = mapped_column(default=None)
    times_called: Mapped[int] = mapped_column(default=0, server_default="0")
    # A different name a later caller gave: an admin accepts or dismisses it; a call never changes a contact's name.
    suggested_name: Mapped[str | None] = mapped_column(String(80), default=None)
    dismissed_name: Mapped[str | None] = mapped_column(String(80), default=None)
    # The numbers of contacts merged into this one (E.164), recognised as this contact too.
    other_numbers: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True), default=None)
    # Kept permanently (#68): retention and caller erasure leave it alone, whatever its source.
    kept: Mapped[bool] = mapped_column(default=False, server_default="0")
    company: Mapped[str | None] = mapped_column(String(120), default=None)
    email: Mapped[str | None] = mapped_column(String(254), default=None)
    job_title: Mapped[str | None] = mapped_column(String(120), default=None)
    notes: Mapped[str | None] = mapped_column(String(1000), default=None)
    # How the receptionist says the name; a suggestion from a later call waits for an admin, like suggested_name.
    say_as: Mapped[str | None] = mapped_column(String(60), default=None)
    suggested_say_as: Mapped[str | None] = mapped_column(String(60), default=None)
    dismissed_say_as: Mapped[str | None] = mapped_column(String(60), default=None)
    # A label for each number, keyed by E.164.
    number_labels: Mapped[dict[str, str] | None] = mapped_column(JSON(none_as_null=True), default=None)
    # Shared lines such as landlines (#80): never identify callers by name upfront; keep a list of callers instead.
    shared_number: Mapped[bool] = mapped_column(default=False, server_default="0")
    shared_names: Mapped[list[dict] | None] = mapped_column(JSON(none_as_null=True), default=None)
