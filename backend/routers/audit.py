"""Read-only audit log. There is deliberately no endpoint that edits or deletes an event."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.dependencies import ADMIN_ROLES, get_db, require_role
from backend.models import AuditEvent, User, UserRole
from backend.schemas.audit import AuditEventOut, AuditEventPage
from backend.services import local_time

router = APIRouter(prefix="/api/audit-events", tags=["audit"])

Category = Literal["auth", "user", "call_logs", "settings", "tenant"]


def _blank(value: str | None) -> str | None:
    return value.strip() or None if value else None


@router.get("", response_model=AuditEventPage)
def list_events(
    category: Category | None = None,
    action: str | None = Query(None, max_length=64),
    outcome: Literal["success", "failure", "denied"] | None = None,
    actor: str | None = Query(None, max_length=254, description="Part of the actor's or subject's email"),
    tenant_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(require_role(ADMIN_ROLES)),
):
    query = select(AuditEvent)
    if user.role != UserRole.super_admin:
        # Admins see their own organisation's trail only: never other tenants' or super-admins' events.
        query = query.where(AuditEvent.tenant_id == user.tenant_id)
    if tenant_id is not None:
        query = query.where(AuditEvent.tenant_id == tenant_id)
    if category:
        query = query.where(AuditEvent.action.startswith(f"{category}.", autoescape=True))
    if action := _blank(action):
        query = query.where(AuditEvent.action == action)
    if outcome:
        query = query.where(AuditEvent.outcome == outcome)
    if actor := _blank(actor):
        needle = actor.lower()
        query = query.where(func.lower(AuditEvent.actor_email).contains(needle, autoescape=True)
                            | func.lower(AuditEvent.subject).contains(needle, autoescape=True))
    start, end = local_time.day_bounds(date_from, date_to, local_time.user_zone(user))
    if start:
        query = query.where(AuditEvent.created_at >= start)
    if end:
        query = query.where(AuditEvent.created_at < end)

    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(AuditEvent.id.desc()).offset((page - 1) * page_size).limit(page_size))
    return AuditEventPage(items=[AuditEventOut.model_validate(r) for r in rows], total=total, page=page,
                          page_size=page_size)
