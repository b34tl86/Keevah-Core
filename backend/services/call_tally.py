"""The hourly call tally: the dashboard reads every number from it, so history outlives data retention.

One row per organisation, local date and local hour: how many calls, how each ended, and their seconds.
No caller details, so retention never deletes it.
"""
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import CallLog, CallTally, SystemSetting, Tenant
from backend.services import local_time

BACKFILL_KEY = "call_tally_backfilled"


def local_slot(started_at: datetime, tz: ZoneInfo) -> tuple[date, int]:
    """The local date and hour of a stored (naive UTC) timestamp."""
    local = started_at.replace(tzinfo=UTC).astimezone(tz)
    return local.date(), local.hour


def _empty(tenant_id: int, slot: tuple[date, int]) -> CallTally:
    return CallTally(tenant_id=tenant_id, local_date=slot[0], hour=slot[1], calls=0, completed=0, transferred=0,
                     voicemail=0, abandoned=0, seconds=0)


def _count(row: CallTally, disposition: str, seconds: int) -> None:
    row.calls += 1
    row.seconds += seconds
    setattr(row, disposition, getattr(row, disposition) + 1)


def record(db: Session, tenant: Tenant, log: CallLog) -> None:
    """Count one call in its slot. The caller commits it with the call."""
    slot = local_slot(log.started_at, local_time.zone(tenant.time_zone))
    row = db.scalar(select(CallTally).where(
        CallTally.tenant_id == tenant.id, CallTally.local_date == slot[0], CallTally.hour == slot[1]))
    if row is None:
        row = _empty(tenant.id, slot)
        db.add(row)
    _count(row, log.disposition.value, log.duration_seconds)


def backfill(db: Session) -> int:
    """Tally every stored call, once (the first start after this feature ships). Returns how many were counted."""
    if db.get(SystemSetting, BACKFILL_KEY) is not None:
        return 0
    counted = 0
    for tenant in db.scalars(select(Tenant)):
        tz = local_time.zone(tenant.time_zone)
        rows: dict[tuple[date, int], CallTally] = {}
        calls = db.execute(select(CallLog.started_at, CallLog.disposition, CallLog.duration_seconds)
                           .where(CallLog.tenant_id == tenant.id))
        for started_at, disposition, seconds in calls:
            slot = local_slot(started_at, tz)
            _count(rows.setdefault(slot, _empty(tenant.id, slot)), disposition.value, seconds)
            counted += 1
        db.add_all(rows.values())
    db.add(SystemSetting(key=BACKFILL_KEY, value={"done": True}))
    db.commit()
    return counted
