"""Read-only audit log. There is deliberately no endpoint that edits or deletes an event."""
from datetime import UTC, date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.models import AuditEvent, Membership, Tenant, User
from backend.permissions import Cap
from backend.schemas.audit import AuditEventOut, AuditEventPage, PersonActivityOut
from backend.services import audit_service, audit_types, local_time
from backend.services.audit_service import org_view_clause
from backend.services.csv_export import csv_lines, csv_safe
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/audit-events", tags=["audit"])

Category = Literal["signins", "calls", "messages", "exports", "users", "settings",
                   "auth", "user", "call_logs", "tenant", "reports"]
EXPORT_ROW_LIMIT = 10_000
CSV_COLUMNS = ["time", "person", "role", "type", "action", "result", "call", "ip"]


def _blank(value: str | None) -> str | None:
    return value.strip() or None if value else None


def _filtered(
    scope: OrgScope, *, category: str | None = None, action: str | None = None, outcome: str | None = None,
    actor: str | None = None, person: int | None = None, call: int | None = None, date_from: date | None = None,
    date_to: date | None = None,
) -> Select:
    """The lines this scope may see that match the filters, for the list and the export alike."""
    query = select(AuditEvent)
    if scope.tenant_id is not None:
        query = query.where(org_view_clause(scope.tenant_id))
    if category:
        query = query.where(audit_types.clause(category))
    if action := _blank(action):
        query = query.where(AuditEvent.action == action)
    if outcome:
        query = query.where(AuditEvent.outcome == outcome)
    if actor := _blank(actor):
        needle = actor.lower()
        query = query.where(func.lower(AuditEvent.actor_email).contains(needle, autoescape=True)
                            | func.lower(AuditEvent.subject).contains(needle, autoescape=True))
    if person is not None:
        query = query.where(AuditEvent.actor_id == person)
        if scope.tenant_id is not None:  # only a member of the organisation; anyone else matches nothing
            query = query.where(AuditEvent.actor_id.in_(
                select(Membership.user_id).where(Membership.tenant_id == scope.tenant_id)))
    if call is not None:
        query = query.where(AuditEvent.target_type == "call_log", AuditEvent.target_id == str(call))
    start, end = local_time.day_bounds(date_from, date_to, scope.zone)
    if start:
        query = query.where(AuditEvent.created_at >= start)
    if end:
        query = query.where(AuditEvent.created_at < end)
    return query


def _filter_params(
    category: Category | None = None,
    action: str | None = Query(None, max_length=64),
    outcome: Literal["success", "failure", "denied", "skipped"] | None = None,
    actor: str | None = Query(None, max_length=254, description="Part of the actor's or subject's email"),
    person: int | None = Query(None, description="A member's user id"),
    call: int | None = Query(None, description="A call's id"),
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    return {"category": category, "action": action, "outcome": outcome, "actor": actor, "person": person,
            "call": call, "date_from": date_from, "date_to": date_to}


@router.get("", response_model=AuditEventPage)
def list_events(
    filters: dict = Depends(_filter_params),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.AUDIT_VIEW, allow_platform=True)),
):
    """An organisation's log (?tenant_id= names it): its own lines and its current members' sign-ins. An operator
    naming one sees what its Owners see; naming none, every line."""
    query = _filtered(scope, **filters)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(AuditEvent.id.desc()).offset((page - 1) * page_size).limit(page_size))
    return AuditEventPage(items=[AuditEventOut.model_validate(r) for r in rows], total=total, page=page,
                          page_size=page_size)


@router.get("/export")
def export_events(
    request: Request,
    filters: dict = Depends(_filter_params),
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.AUDIT_VIEW, allow_platform=True)),
):
    """The lines the same filters list, newest first, as CSV (at most 10,000). The export is itself logged."""
    events = db.scalars(_filtered(scope, **filters).order_by(AuditEvent.id.desc()).limit(EXPORT_ROW_LIMIT)).all()
    operator = scope.tenant_id is None
    names = {i: n for i, n in db.execute(select(Tenant.id, Tenant.name))} if operator else {}
    rows = []
    for e in events:
        when = e.created_at.replace(tzinfo=UTC).astimezone(scope.zone).isoformat(timespec="seconds")
        row = [when, e.actor_email or e.subject, e.actor_role, audit_types.group_of(e.action), e.action, e.outcome,
               e.target_id if e.target_type == "call_log" else None, e.ip]
        if operator:
            row.append(names.get(e.tenant_id))
        rows.append([csv_safe(v) for v in row])
    used = {k: v.isoformat() if isinstance(v, date) else v for k, v in filters.items()
            if v is not None and v != ""}
    audit_service.record_in(db, scope, "audit.exported", request=request, details={"filters": used, "rows": len(rows)})
    db.commit()
    filename = f"audit-log-{utcnow():%Y%m%d-%H%M%S}.csv"
    header = [*CSV_COLUMNS, "organisation"] if operator else CSV_COLUMNS
    return StreamingResponse(
        csv_lines(header, rows), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/people/{user_id}", response_model=PersonActivityOut)
def person_activity(
    user_id: int,
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(Cap.AUDIT_VIEW, allow_platform=True)),
):
    """When a person last signed in and last did anything the log records. Someone outside the organisation looks
    like no one at all; an operator sees anyone."""
    user = db.get(User, user_id)
    if user is not None and scope.tenant_id is not None and db.scalar(
            select(Membership.id).where(Membership.user_id == user_id, Membership.tenant_id == scope.tenant_id)
    ) is None:
        user = None
    if user is None:
        raise HTTPException(404, "Person not found")
    last_active = db.scalar(select(func.max(_filtered(scope, person=user_id).subquery().c.created_at)))
    return PersonActivityOut(user_id=user.id, email=user.email, name=user.full_name,
                             last_sign_in=user.last_login_at, last_active=last_active)
