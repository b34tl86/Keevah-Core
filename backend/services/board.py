"""The board of organisations: one row per client with its status, today's calls and what needs attention.

Operators see every organisation (deactivated ones included, marked), or the one they name; a member sees the
organisation in use. A department-limited member's row counts only their departments' calls and hides failed emails.
"Today" is each organisation's own calendar day; problem counts cover the last 24 hours.
"""
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import AuditEvent, CallLog, Tenant
from backend.services import local_time
from backend.services.call_service import in_scope
from backend.services.live_calls import registry
from backend.services.system_status import AI_PROBLEM_END_REASONS
from telephony.hours import DAYS, office_status

if TYPE_CHECKING:
    from backend.services.scope import OrgScope

MAX_CALL_TIMES = 500  # a day's ticks on the 24-hour strip; the count stays exact beyond this


class BoardRow(BaseModel):
    id: int
    name: str
    is_active: bool
    receptionist_name: str | None
    ai_voice: str
    time_zone: str
    open: bool
    hours_set: bool
    reopens: str | None
    hours_today: list[list[str]]
    calls_today: int
    call_times_today: list[datetime]
    last_call_at: datetime | None
    live_calls: int
    ai_problems_24h: int
    failed_emails_24h: int | None  # None: hidden (a department-limited person)


class Board(BaseModel):
    generated_at: datetime
    organisations: list[BoardRow]


def _per_tenant(db: Session, query) -> dict[int, int]:
    return dict(db.execute(query).all())


def build_board(db: Session, scope: "OrgScope") -> Board:
    now = local_time._now()
    stored_now = now.replace(tzinfo=None)  # timestamps are stored as naive UTC
    since = stored_now - timedelta(hours=24)
    query = select(Tenant).order_by(Tenant.name)
    if scope.tenant is not None:
        query = query.where(Tenant.id == scope.tenant.id)
    tenants = db.scalars(query).all()
    ids = [t.id for t in tenants]
    mine = in_scope(scope)  # a department-limited person counts only their departments' calls
    mine.append(CallLog.disposition != "blocked")  # a blocked call (issue #35) never reached the receptionist

    ai_problems = _per_tenant(db, select(CallLog.tenant_id, func.count()).where(
        CallLog.tenant_id.in_(ids), CallLog.is_test.is_(False), CallLog.started_at >= since,
        CallLog.end_reason.in_(AI_PROBLEM_END_REASONS), *mine,
    ).group_by(CallLog.tenant_id))
    failed_emails = _per_tenant(db, select(AuditEvent.tenant_id, func.count()).where(
        AuditEvent.tenant_id.in_(ids), AuditEvent.action.in_(("call_logs.email_failed", "call_logs.email_not_sent")),
        AuditEvent.created_at >= since,
    ).group_by(AuditEvent.tenant_id))
    last_calls = dict(db.execute(select(CallLog.tenant_id, func.max(CallLog.started_at)).where(
        CallLog.tenant_id.in_(ids), CallLog.is_test.is_(False), *mine).group_by(CallLog.tenant_id)).all())

    rows = []
    for tenant in tenants:
        tz = local_time.zone(tenant.time_zone or "UTC")
        local = now.astimezone(tz)
        midnight = local_time.start_of_day(local.date(), tz)
        today = select(CallLog.started_at).where(CallLog.tenant_id == tenant.id, CallLog.is_test.is_(False),
                                                   CallLog.started_at >= midnight, *mine)
        status = office_status(tenant.opening_hours, tenant.time_zone, now)
        rows.append(BoardRow(
            id=tenant.id, name=tenant.name, is_active=tenant.is_active,
            receptionist_name=tenant.receptionist_name, ai_voice=tenant.ai_voice or "Aoede",
            time_zone=tenant.time_zone or "UTC",
            open=status.open, hours_set=bool(tenant.opening_hours), reopens=status.reopens,
            hours_today=sorted((tenant.opening_hours or {}).get(DAYS[local.weekday()]) or []),
            calls_today=db.scalar(select(func.count()).select_from(today.subquery())),
            call_times_today=list(db.scalars(today.order_by(CallLog.started_at).limit(MAX_CALL_TIMES))),
            last_call_at=last_calls.get(tenant.id),
            live_calls=len(registry.active(tenant.id, scope.departments)),
            ai_problems_24h=ai_problems.get(tenant.id, 0),
            failed_emails_24h=None if scope.departments is not None else failed_emails.get(tenant.id, 0),
        ))
    return Board(generated_at=stored_now, organisations=rows)
