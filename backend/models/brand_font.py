"""An organisation's uploaded font (#22), one file per slot: "400", "500", "600", "700" or "variable" (one variable
font instead of the four). Stored here as the WOFF2 Keevah wrote from the upload (services/font_check.py), so it goes
with the organisation's backups and erasure, and served by its sha256."""
from datetime import datetime

from sqlalchemy import ForeignKey, LargeBinary, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class BrandFont(Base):
    __tablename__ = "brand_fonts"
    __table_args__ = (UniqueConstraint("tenant_id", "slot", name="uq_brand_fonts_tenant_slot"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    slot: Mapped[str] = mapped_column(String(8))  # brand_fonts.SLOTS
    data: Mapped[bytes] = mapped_column(LargeBinary)  # WOFF2
    sha256: Mapped[str] = mapped_column(String(64))  # of data; its first 16 characters name the file in its URL
    weight_min: Mapped[int] = mapped_column(SmallInteger)  # the slot's weight, or a variable font's wght range
    weight_max: Mapped[int] = mapped_column(SmallInteger)
    filename: Mapped[str] = mapped_column(String(100))  # as uploaded, control characters removed
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
