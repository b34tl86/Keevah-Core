"""Calls and minutes per organisation per month, read from the call tally (so it outlives data retention).

A call belongs to the month of its organisation's local date. Minutes are each call rounded up to a whole
minute. Test calls are never tallied.
"""
from dataclasses import dataclass
from datetime import UTC, date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import CallTally, Tenant
from backend.services import ai_cost, local_time

MAX_MONTHS = 60


@dataclass(frozen=True)
class MonthUsage:
    month: str
    calls: int
    minutes: int
    blocked: int = 0  # calls turned away by a blocklist (issue #35): never in calls or minutes


@dataclass(frozen=True)
class OrgUsage:
    tenant_id: int
    name: str
    calls: int
    minutes: int
    estimated_cost: float | None


def _month_of(local_date):
    return func.strftime("%Y-%m", local_date)


def recent_months(today: date, months: int) -> list[str]:
    year, month = today.year, today.month
    out = []
    for _ in range(months):
        out.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return out


def monthly(db: Session, tenant_id: int, months: int = 12, today: date | None = None) -> list[MonthUsage]:
    """Newest first, including this month, back to the earlier of the organisation's creation month (in its own
    time zone) and its earliest month with calls, but never more than `months`; months without calls show 0."""
    months = max(1, min(months, MAX_MONTHS))
    tenant = db.get(Tenant, tenant_id)
    tz = local_time.zone(tenant.time_zone if tenant else "UTC")
    if today is None:
        today = local_time.today(tz)
    month = _month_of(CallTally.local_date)
    earliest = db.scalar(select(func.min(month)).where(CallTally.tenant_id == tenant_id))
    if tenant is not None and tenant.created_at is not None:
        created = tenant.created_at.replace(tzinfo=UTC).astimezone(tz)
        start = f"{created.year:04d}-{created.month:02d}"
        earliest = min(earliest, start) if earliest else start
    wanted = recent_months(today, months)
    if earliest:
        wanted = [m for m in wanted if m >= earliest] or wanted[:1]
    found = {m: (c, n, b) for m, c, n, b in db.execute(
        select(month, func.sum(CallTally.calls), func.sum(CallTally.rounded_minutes), func.sum(CallTally.blocked))
        .where(CallTally.tenant_id == tenant_id, month.in_(wanted)).group_by(month))}
    return [MonthUsage(m, *(int(v or 0) for v in found.get(m, (0, 0, 0)))) for m in wanted]


def by_organisation(db: Session, month: str) -> list[OrgUsage]:
    """Every organisation's calls and minutes in `month` (YYYY-MM), with the AI cost estimate when a rate applies."""
    period = ai_cost.rate_for(ai_cost.get_rates(db), month)
    tally_month = _month_of(CallTally.local_date)
    totals = {t: (c, n) for t, c, n in db.execute(
        select(CallTally.tenant_id, func.sum(CallTally.calls), func.sum(CallTally.rounded_minutes))
        .where(tally_month == month).group_by(CallTally.tenant_id))}
    rows = []
    for tenant in db.scalars(select(Tenant).order_by(Tenant.name, Tenant.id)):
        calls, minutes = (int(v) for v in totals.get(tenant.id, (0, 0)))
        rows.append(OrgUsage(tenant.id, tenant.name, calls, minutes, ai_cost.estimate(minutes, calls, period)))
    return rows
