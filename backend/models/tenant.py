from datetime import datetime

from sqlalchemy import JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    subdomain: Mapped[str] = mapped_column(String(63), unique=True, index=True)
    pbx_host: Mapped[str] = mapped_column(String(255))
    pbx_port: Mapped[int] = mapped_column(default=5038)
    ami_username: Mapped[str] = mapped_column(String(100))
    ami_password_enc: Mapped[str] = mapped_column(Text)
    ai_persona_prompt: Mapped[str] = mapped_column(Text)
    ai_fallback_extension: Mapped[str] = mapped_column(String(32))
    department_extensions: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
