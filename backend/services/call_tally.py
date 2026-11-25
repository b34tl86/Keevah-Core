"""The hourly call tally: the dashboard reads every number from it, so history outlives data retention.

One row per organisation, local date and local hour: how many calls, how each ended, and their seconds.
No caller details, so retention never deletes it.
"""
import math
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.models import CallLog, CallTally, CallTallyBreakdown, SystemSetting, Tenant
from backend.services import local_time
from telephony.hours import office_status

BACKFILL_KEY = "call_tally_backfilled"
BACKFILL_V2_KEY = "call_tally_backfilled_v2"
BACKFILL_V3_KEY = "call_tally_backfilled_v3"


def rounded_minutes(seconds: int) -> int:
    """Billable minutes of one call: any part of a minute counts as a whole one."""
    return math.ceil(max(seconds, 0) / 60)


def local_slot(started_at: datetime, tz: ZoneInfo) -> tuple[date, int]:
    """The local date and hour of a stored (naive UTC) timestamp."""
    local = started_at.replace(tzinfo=UTC).astimezone(tz)
    return local.date(), local.hour


def is_after_hours(tenant: Tenant, started_at: datetime) -> bool | None:
    """Whether a stored (naive UTC) time falls outside opening hours; None when no hours are set."""
    if not tenant.opening_hours:
        return None
    return not office_status(tenant.opening_hours, tenant.time_zone, started_at.replace(tzinfo=UTC)).open


def department_name(tenant: Tenant, extension: str) -> str:
    """The department that owns an extension, or "ext NNNN" when none does."""
    names = {ext: name for name, ext in (tenant.department_extensions or {}).items()}
    return names.get(extension, f"ext {extension}")


def reached(attempts: list[dict] | None) -> list[dict]:
    """The attempts that reached someone, in order. A staff member dialling out reached nobody on the staff list:
    never counted as put through."""
    return [a for a in attempts or [] if a.get("outcome") in ("put_through", "accepted") and not a.get("dialled")]


def breakdown_keys(tenant: Tenant, intent: str | None, extension: str | None,
                    attempts: list[dict] | None = None) -> list[tuple[str, str]]:
    """What a call counts under. The last attempt that reached someone decides the department and the person;
    without one, the extension it was transferred to names the department."""
    keys = [("intent", intent or "none")]
    hit = reached(attempts)
    if hit:
        if hit[-1].get("department"):
            keys.append(("department", hit[-1]["department"]))
        if hit[-1].get("person"):
            keys.append(("person", hit[-1]["person"]))
    elif extension and not any(a.get("dialled") for a in attempts or []):  # a dial-out isn't a department
        keys.append(("department", department_name(tenant, extension)))
    return keys


def _empty(tenant_id: int, slot: tuple[date, int]) -> CallTally:
    return CallTally(tenant_id=tenant_id, local_date=slot[0], hour=slot[1], calls=0, completed=0, transferred=0,
                     voicemail=0, abandoned=0, seconds=0)


def _count(row: CallTally, disposition: str, seconds: int) -> None:
    row.calls += 1
    row.seconds += seconds
    setattr(row, disposition, getattr(row, disposition) + 1)


def record(db: Session, tenant: Tenant, log: CallLog) -> None:
    """Count one call in its slot. The caller commits it with the call.

    One INSERT ... ON CONFLICT DO UPDATE that adds to the stored numbers, so two calls saved at the same
    moment both count (a read, then a write of the new total, would lose one or hit the unique key).
    """
    if log.is_test:
        return  # a test of the set-up is not usage
    local_date, hour = local_slot(log.started_at, local_time.zone(tenant.time_zone))
    if log.disposition.value == "blocked":  # turned away before the AI answered (issue #35): counted apart, not usage
        stmt = insert(CallTally).values(tenant_id=tenant.id, local_date=local_date, hour=hour, calls=0, completed=0,
                                        transferred=0, voicemail=0, abandoned=0, seconds=0, after_hours=0,
                                        rounded_minutes=0, blocked=1)
        db.execute(stmt.on_conflict_do_update(index_elements=["tenant_id", "local_date", "hour"],
                                              set_={"blocked": CallTally.blocked + 1}))
        return
    outcome = log.disposition.value
    outcomes = {"completed": 0, "transferred": 0, "voicemail": 0, "abandoned": 0, outcome: 1}
    seconds = log.duration_seconds
    minutes = rounded_minutes(seconds)
    after_hours = 1 if is_after_hours(tenant, log.started_at) else 0
    stmt = insert(CallTally).values(tenant_id=tenant.id, local_date=local_date, hour=hour, calls=1,
                                    seconds=seconds, after_hours=after_hours, rounded_minutes=minutes, **outcomes)
    db.execute(stmt.on_conflict_do_update(
        index_elements=["tenant_id", "local_date", "hour"],
        set_={"calls": CallTally.calls + 1, "seconds": CallTally.seconds + seconds,
              "after_hours": CallTally.after_hours + after_hours,
              "rounded_minutes": CallTally.rounded_minutes + minutes, outcome: getattr(CallTally, outcome) + 1},
    ))
    keys = breakdown_keys(tenant, log.intent_detected, log.transferred_to_extension, log.transfer_attempts)
    _add_breakdowns(db, tenant.id, {(local_date, kind, key): 1 for kind, key in keys})


def _add_breakdowns(db: Session, tenant_id: int, counts: dict[tuple[date, str, str], int]) -> None:
    """Add calls to the intent and department counts, keyed (local date, kind, key).

    INSERT ... ON CONFLICT DO UPDATE adds to a row that is already there instead of hitting the unique key.
    """
    if not counts:
        return
    stmt = insert(CallTallyBreakdown)
    db.execute(stmt.on_conflict_do_update(
        index_elements=["tenant_id", "local_date", "kind", "key"],
        set_={"calls": CallTallyBreakdown.calls + stmt.excluded.calls},
    ), [{"tenant_id": tenant_id, "local_date": day, "kind": kind, "key": key, "calls": n}
        for (day, kind, key), n in counts.items()])


def backfill(db: Session) -> int:
    """Tally every stored call, once (the first start after this feature ships). Returns how many were counted.

    A second pass, also once, adds after-hours counts and the intent/department breakdowns to those rows.
    """
    counted = _backfill_hourly(db)
    _backfill_v2(db)
    _backfill_v3(db)
    return counted


def _backfill_v2(db: Session) -> None:
    if db.get(SystemSetting, BACKFILL_V2_KEY) is not None:
        return
    for tenant in db.scalars(select(Tenant)):
        tz = local_time.zone(tenant.time_zone)
        after_hours: dict[tuple[date, int], int] = {}
        breakdowns: dict[tuple[date, str, str], int] = {}
        calls = db.execute(select(CallLog.started_at, CallLog.intent_detected, CallLog.transferred_to_extension)
                           .where(CallLog.tenant_id == tenant.id))
        for started_at, intent, extension in calls:
            slot = local_slot(started_at, tz)
            if is_after_hours(tenant, started_at):
                after_hours[slot] = after_hours.get(slot, 0) + 1
            for kind, key in breakdown_keys(tenant, intent, extension):
                breakdowns[(slot[0], kind, key)] = breakdowns.get((slot[0], kind, key), 0) + 1
        for row in db.scalars(select(CallTally).where(CallTally.tenant_id == tenant.id)):
            row.after_hours = after_hours.get((row.local_date, row.hour), 0)
        _add_breakdowns(db, tenant.id, breakdowns)
    db.add(SystemSetting(key=BACKFILL_V2_KEY, value={"done": True}))
    db.commit()


def _backfill_v3(db: Session) -> None:
    """Fill in rounded minutes, once. Surviving calls are rounded one by one; the seconds of calls that data
    retention already deleted can only be rounded as a lump, so those slots use ceil(seconds / 60)."""
    if db.get(SystemSetting, BACKFILL_V3_KEY) is not None:
        return
    for tenant in db.scalars(select(Tenant)):
        tz = local_time.zone(tenant.time_zone)
        kept: dict[tuple[date, int], list[int]] = {}  # slot -> [calls, seconds, rounded minutes]
        calls = db.execute(select(CallLog.started_at, CallLog.duration_seconds)
                           .where(CallLog.tenant_id == tenant.id, CallLog.is_test.is_(False)))
        for started_at, seconds in calls:
            total = kept.setdefault(local_slot(started_at, tz), [0, 0, 0])
            total[0] += 1
            total[1] += seconds
            total[2] += rounded_minutes(seconds)
        for row in db.scalars(select(CallTally).where(CallTally.tenant_id == tenant.id)):
            n, seconds, minutes = kept.get((row.local_date, row.hour), [0, 0, 0])
            purged = row.calls - n
            row.rounded_minutes = minutes + (rounded_minutes(row.seconds - seconds) if purged > 0 else 0)
    db.add(SystemSetting(key=BACKFILL_V3_KEY, value={"done": True}))
    db.commit()


def _backfill_hourly(db: Session) -> int:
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
