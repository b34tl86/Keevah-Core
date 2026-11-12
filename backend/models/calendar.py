"""Appointment booking (issue #39): each organisation's connected calendars, its booking settings, sign-ins to Google
or Microsoft still in progress, and the appointments Keeva booked on calls."""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow
from backend.models.types import EncryptedText


class CalendarConnection(Base):
    """One Google or Microsoft 365 calendar an organisation connected: its own, a department's or a person's."""
    __tablename__ = "calendar_connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(16))  # google | microsoft
    owner_kind: Mapped[str] = mapped_column(String(16))  # organisation | department | person
    owner_name: Mapped[str | None] = mapped_column(String(80), default=None)  # department key or staff name
    account: Mapped[str | None] = mapped_column(String(254), default=None)  # the account's email address
    calendar_id: Mapped[str] = mapped_column(String(254), default="primary")
    # Encrypted with DB_ENCRYPT_KEY. The refresh token is what keeps the connection working.
    refresh_token_enc: Mapped[str] = mapped_column(Text)
    access_token_enc: Mapped[str | None] = mapped_column(Text, default=None)
    access_expires_at: Mapped[datetime | None] = mapped_column(default=None)
    status: Mapped[str] = mapped_column(String(16), default="connected")  # connected | reconnect
    last_error: Mapped[str | None] = mapped_column(String(300), default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[str | None] = mapped_column(String(254), default=None)


class CalendarOAuthState(Base):
    """A calendar sign-in started from the dashboard, until Google or Microsoft sends the person back. Bound to the
    person and the browser session that started it; used once; ten minutes at most."""
    __tablename__ = "calendar_oauth_states"

    state: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    session_id: Mapped[str] = mapped_column(String(32))
    provider: Mapped[str] = mapped_column(String(16))
    owner_kind: Mapped[str] = mapped_column(String(16))
    owner_name: Mapped[str | None] = mapped_column(String(80), default=None)
    reconnect_id: Mapped[int | None] = mapped_column(default=None)
    code_verifier_enc: Mapped[str] = mapped_column(Text)
    redirect_uri: Mapped[str] = mapped_column(String(500))
    expires_at: Mapped[datetime]


class BookingSettings(Base):
    """An organisation's booking settings, one validated JSON document (backend/services/calendar/settings.py)."""
    __tablename__ = "booking_settings"

    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class Appointment(Base):
    """An appointment Keeva booked on a call. Only these can be moved or cancelled by callers."""
    __tablename__ = "appointments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "booking_key"),
        Index("ix_appointments_tenant_start", "tenant_id", "start_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    connection_id: Mapped[int | None] = mapped_column(ForeignKey("calendar_connections.id", ondelete="SET NULL"))
    provider: Mapped[str] = mapped_column(String(16))
    provider_event_id: Mapped[str | None] = mapped_column(String(1024), default=None)
    calendar_label: Mapped[str | None] = mapped_column(String(200), default=None)
    type_id: Mapped[str] = mapped_column(String(40))
    type_name: Mapped[str] = mapped_column(String(80))
    start_at: Mapped[datetime]  # naive UTC
    end_at: Mapped[datetime]
    time_zone: Mapped[str] = mapped_column(String(64))
    caller_name: Mapped[str | None] = mapped_column(String(200), default=None)
    caller_number: Mapped[str | None] = mapped_column(String(64), default=None, index=True)
    caller_email: Mapped[str | None] = mapped_column(String(254), default=None)
    notes: Mapped[str | None] = mapped_column(EncryptedText, default=None)
    status: Mapped[str] = mapped_column(String(16), default="booked")  # booked | cancelled
    call_uuid: Mapped[str | None] = mapped_column(String(36), default=None, index=True)  # the call that booked it
    # Same call, type and start: a retried request finds the booking it already made.
    booking_key: Mapped[str] = mapped_column(String(120))
    # [{action, at, call_uuid, from}]: booked, rescheduled, cancelled.
    history: Mapped[list[dict]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
