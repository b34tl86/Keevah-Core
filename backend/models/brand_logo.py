"""An organisation's logo (#22), one per theme: `light` for the light theme, `dark` for the dark one. The image is
stored here, already re-encoded as PNG with no metadata, so it goes with the organisation's backups and erasure."""
from datetime import datetime

from sqlalchemy import ForeignKey, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class BrandLogo(Base):
    __tablename__ = "brand_logos"
    __table_args__ = (UniqueConstraint("tenant_id", "variant", name="uq_brand_logos_tenant_variant"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    variant: Mapped[str] = mapped_column(String(5))  # "light" | "dark"
    content_type: Mapped[str] = mapped_column(String(32))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
