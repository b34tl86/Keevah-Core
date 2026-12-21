"""Append-only audit trail of sign-ins and administrative actions."""
from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String, event
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_subject_action_time", "subject", "action", "created_at"),
                      # one call's lines, for its email history and the Audit log's call filter
                      Index("ix_audit_events_tenant_target", "tenant_id", "target_type", "target_id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)  # e.g. "auth.login_failed", "user.updated"
    outcome: Mapped[str] = mapped_column(String(16), default="success")  # success | failure | denied
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    actor_email: Mapped[str | None] = mapped_column(String(254))  # kept even if the user is renamed or removed
    # The actor's role at the time: owner | admin | manager | staff | super_admin. None for the system and old lines.
    actor_role: Mapped[str | None] = mapped_column(String(80))
    # No foreign key: the trail must outlive the organisation it describes.
    tenant_id: Mapped[int | None] = mapped_column(index=True)
    subject: Mapped[str | None] = mapped_column(String(254))  # the account an attempt was about, e.g. a sign-in email
    target_type: Mapped[str | None] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSON, default=dict)


# Append-only. The one exception is services/org_erasure.py: removing an organisation blanks its earlier lines'
# details with a Core UPDATE (which these ORM listeners don't see).
@event.listens_for(AuditEvent, "before_update")
def _refuse_update(*_args) -> None:
    raise PermissionError("Audit events are append-only")


@event.listens_for(AuditEvent, "before_delete")
def _refuse_delete(*_args) -> None:
    raise PermissionError("Audit events are append-only")
