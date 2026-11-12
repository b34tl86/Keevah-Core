"""Dashboard numbers for any dates, read from the hourly call tally.

Every organisation counts its own days and hours: "today" starts at its own midnight, a range covers its own
dates, and the hourly chart uses its local hours, so the chart always adds up to the totals.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import CallLog, CallTally, CallTallyBreakdown, Tenant
from backend.services import call_tally, local_time
from backend.services.call_service import department_clause

PRESETS = ("today", "yesterday", "7d", "30d")
MAX_DAYS = 366
# Days back from the organisation's today to the first and last day of each quick range.
_PRESET_SPAN = {"today": (0, 0), "yesterday": (1, 1), "7d": (6, 0), "30d": (29, 0)}
_CHANGE_KEYS = ("calls", "handled", "abandoned", "seconds", "average_seconds")


class PeriodError(ValueError):
    """Dates that can't be shown; `field` is the query parameter at fault: "range", "from" or "to"."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message


@dataclass(frozen=True)
class Period:
    preset: str | None
    date_from: date | None
    date_to: date | None


def parse_period(range_: str | None, date_from: date | None, date_to: date | None, today: date) -> Period:
    """A quick range or chosen dates; nothing means today. `today` is the latest today of the organisations shown."""
    if range_ is not None:
        if range_ not in PRESETS:
            raise PeriodError("range", "Choose today, yesterday, 7 days or 30 days.")
        if date_from is not None or date_to is not None:
            raise PeriodError("range", "Choose a quick range or dates, not both.")
        return Period(range_, None, None)
    if date_from is None and date_to is None:
        return Period("today", None, None)
    if date_to is None:
        raise PeriodError("to", "Choose the last day too.")
    if date_from is None:
        raise PeriodError("from", "Choose the first day too.")
    if date_to < date_from:
        raise PeriodError("to", "The last day can't be before the first.")
    if date_to > today:
        raise PeriodError("to", "The last day can't be in the future.")
    if (date_to - date_from).days + 1 > MAX_DAYS:
        raise PeriodError("from", f"Choose at most {MAX_DAYS} days.")
    return Period(None, date_from, date_to)


def org_days(period: Period, org_today: date) -> tuple[date, date]:
    """An organisation's own first and last day of the period."""
    if period.preset is not None:
        back_first, back_last = _PRESET_SPAN[period.preset]
        return org_today - timedelta(days=back_first), org_today - timedelta(days=back_last)
    return period.date_from, period.date_to  # type: ignore[return-value]  # parse_period guarantees both


class Totals(BaseModel):
    calls: int
    handled: int  # the receptionist dealt with it: answered, put through or took a message
    abandoned: int  # hung up before being helped
    seconds: int
    average_seconds: int


class Outcomes(BaseModel):
    completed: int
    transferred: int
    voicemail: int
    abandoned: int


class Bucket(BaseModel):
    index: int
    label: str  # "09" for an hour, an ISO date for a day
    counts: dict[int, int]  # tenant id -> calls; organisations with none are left out
    handled: int  # completed + transferred + voicemail, all organisations
    abandoned: int
    seconds: int


class OrgStats(BaseModel):
    tenant_id: int
    totals: Totals
    after_hours: int | None  # None when the organisation has no opening hours
    messages: int  # voicemail taken


class Stats(BaseModel):
    granularity: Literal["hour", "day"]
    first_day: date  # the viewer's
    last_day: date
    days: int
    includes_today: bool
    totals: Totals
    previous: Totals  # the same number of days just before, cut at this hour when the dates include today
    change: dict[str, float | None]  # (now - before) / before; None when there was nothing before
    outcomes: Outcomes
    buckets: list[Bucket]
    organisations: list[OrgStats]  # busiest first, every organisation in view
    by_weekday_hour: list[list[int]]  # calls, Monday first, 7 x 24; empty for a single date
    intents: dict[str, int]  # current period, all organisations in view
    departments: dict[str, int]
    people: dict[str, int]


@dataclass
class _Sums:
    calls: int = 0
    completed: int = 0
    transferred: int = 0
    voicemail: int = 0
    abandoned: int = 0
    seconds: int = 0
    after_hours: int = 0

    def add(self, row) -> None:
        for name in ("calls", "completed", "transferred", "voicemail", "abandoned", "seconds", "after_hours"):
            setattr(self, name, getattr(self, name) + getattr(row, name))

    def totals(self) -> Totals:
        return Totals(calls=self.calls, handled=self.completed + self.transferred + self.voicemail,
                      abandoned=self.abandoned, seconds=self.seconds,
                      average_seconds=round(self.seconds / self.calls) if self.calls else 0)


@dataclass
class _Window:
    first: date
    last: date
    prev_first: date
    prev_last: date
    cut_hour: int | None  # the dates include today: compare the previous last day only up to this local hour
    current: _Sums = field(default_factory=_Sums)
    previous: _Sums = field(default_factory=_Sums)


def _window(tenant: Tenant, period: Period) -> _Window:
    tz = local_time.zone(tenant.time_zone)
    today = local_time.today(tz)
    first, last = org_days(period, today)
    days = (last - first).days + 1
    cut = local_time._now().astimezone(tz).hour if last == today else None
    return _Window(first, last, first - timedelta(days=days), first - timedelta(days=1), cut)


def _change(now: Totals, before: Totals) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for key in _CHANGE_KEYS:
        old, new = getattr(before, key), getattr(now, key)
        out[key] = (new - old) / old if old else None
    return out


@dataclass
class _Row:
    """One organisation's local hour, shaped like a row of the tally query."""
    tenant_id: int
    local_date: date
    hour: int
    calls: int = 0
    completed: int = 0
    transferred: int = 0
    voicemail: int = 0
    abandoned: int = 0
    seconds: int = 0
    after_hours: int = 0


@dataclass(frozen=True)
class _Crumb:
    """One organisation's day under one intent, department or person, shaped like a row of the breakdown query."""
    tenant_id: int
    local_date: date
    kind: str
    key: str
    calls: int


def _tally_rows(db: Session, windows: dict[int, _Window]) -> list:
    if not windows:
        return []
    return db.execute(
        select(CallTally.tenant_id, CallTally.local_date, CallTally.hour,
               func.sum(CallTally.calls).label("calls"), func.sum(CallTally.completed).label("completed"),
               func.sum(CallTally.transferred).label("transferred"),
               func.sum(CallTally.voicemail).label("voicemail"), func.sum(CallTally.abandoned).label("abandoned"),
               func.sum(CallTally.seconds).label("seconds"),
               func.sum(CallTally.after_hours).label("after_hours"))
        .where(CallTally.tenant_id.in_(windows),
               CallTally.local_date.between(min(w.prev_first for w in windows.values()),
                                            max(w.last for w in windows.values())))
        .group_by(CallTally.tenant_id, CallTally.local_date, CallTally.hour)
    ).all()


def _tally_crumbs(db: Session, windows: dict[int, _Window]) -> list:
    if not windows:
        return []
    return db.execute(
        select(CallTallyBreakdown.tenant_id, CallTallyBreakdown.local_date, CallTallyBreakdown.kind,
               CallTallyBreakdown.key, func.sum(CallTallyBreakdown.calls).label("calls"))
        .where(CallTallyBreakdown.tenant_id.in_(windows),
               CallTallyBreakdown.local_date.between(min(w.first for w in windows.values()),
                                                     max(w.last for w in windows.values())))
        .group_by(CallTallyBreakdown.tenant_id, CallTallyBreakdown.local_date, CallTallyBreakdown.kind,
                  CallTallyBreakdown.key)
    ).all()


def _call_rows(db: Session, tenants: list[Tenant], windows: dict[int, _Window],
               departments: frozenset[str]) -> tuple[list[_Row], list[_Crumb]]:
    """The tally's rows and breakdowns, worked out from the departments' calls (test calls left out), each in its
    local hour and counted as call_tally counts it, so the rest of build_stats reads them unchanged."""
    rows: dict[tuple[int, date, int], _Row] = {}
    crumbs: dict[tuple[int, date, str, str], int] = {}
    for tenant in tenants:
        w, tz = windows[tenant.id], local_time.zone(tenant.time_zone)
        calls = db.scalars(select(CallLog).where(
            CallLog.tenant_id == tenant.id, CallLog.is_test.is_(False), CallLog.disposition != "blocked",
            CallLog.started_at >= local_time.start_of_day(w.prev_first, tz),
            CallLog.started_at < local_time.start_of_day(w.last + timedelta(days=1), tz),
            department_clause(tenant, departments)))
        for call in calls:
            day, hour = call_tally.local_slot(call.started_at, tz)
            row = rows.setdefault((tenant.id, day, hour), _Row(tenant.id, day, hour))
            row.calls += 1
            row.seconds += call.duration_seconds
            setattr(row, call.disposition.value, getattr(row, call.disposition.value) + 1)
            row.after_hours += 1 if call_tally.is_after_hours(tenant, call.started_at) else 0
            if w.first <= day <= w.last:
                for kind, key in call_tally.breakdown_keys(tenant, call.intent_detected,
                                                           call.transferred_to_extension, call.transfer_attempts):
                    crumbs[(tenant.id, day, kind, key)] = crumbs.get((tenant.id, day, kind, key), 0) + 1
    return list(rows.values()), [_Crumb(*k, calls=n) for k, n in crumbs.items()]


def build_stats(db: Session, tenants: list[Tenant], period: Period, viewer_zone: ZoneInfo, *,
                departments: frozenset[str] | None = None) -> Stats:
    """With departments (a department-limited person, one organisation): the numbers come from those departments'
    calls in the call logs, not from the tally, so their history stops at the organisation's data retention."""
    windows = {t.id: _window(t, period) for t in tenants}
    first_day, last_day = org_days(period, local_time.today(viewer_zone))
    days = (last_day - first_day).days + 1
    hourly = days == 1
    size = 24 if hourly else days
    buckets: list[dict[int, int]] = [{} for _ in range(size)]
    bucket_sums = [_Sums() for _ in range(size)]
    grid = [] if hourly else [[0] * 24 for _ in range(7)]

    if departments is None:
        rows, crumbs = _tally_rows(db, windows), _tally_crumbs(db, windows)
    else:
        rows, crumbs = _call_rows(db, tenants, windows, departments)

    for row in rows:
        w = windows[row.tenant_id]
        if w.first <= row.local_date <= w.last:
            w.current.add(row)
            index = row.hour if hourly else (row.local_date - w.first).days
            buckets[index][row.tenant_id] = buckets[index].get(row.tenant_id, 0) + row.calls
            bucket_sums[index].add(row)
            if grid:
                grid[row.local_date.weekday()][row.hour] += row.calls
        elif w.prev_first <= row.local_date <= w.prev_last:
            if w.cut_hour is not None and row.local_date == w.prev_last and row.hour > w.cut_hour:
                continue  # later in the day than it is now: not comparable yet
            w.previous.add(row)

    intents: dict[str, int] = {}
    by_department: dict[str, int] = {}
    people: dict[str, int] = {}
    for crumb in crumbs:
        w = windows[crumb.tenant_id]
        if w.first <= crumb.local_date <= w.last:
            target = {"intent": intents, "department": by_department, "person": people}.get(crumb.kind)
            if target is not None:
                target[crumb.key] = target.get(crumb.key, 0) + crumb.calls

    group, previous = _Sums(), _Sums()
    for w in windows.values():
        group.add(w.current)
        previous.add(w.previous)
    totals, before = group.totals(), previous.totals()
    names = {t.id: t.name.lower() for t in tenants}
    hours = {t.id: bool(t.opening_hours) for t in tenants}
    organisations = sorted((OrgStats(tenant_id=tid, totals=w.current.totals(),
                                     after_hours=w.current.after_hours if hours[tid] else None,
                                     messages=w.current.voicemail) for tid, w in windows.items()),
                           key=lambda o: (-o.totals.calls, names[o.tenant_id]))
    return Stats(
        granularity="hour" if hourly else "day", first_day=first_day, last_day=last_day, days=days,
        includes_today=any(w.cut_hour is not None for w in windows.values()),
        totals=totals, previous=before, change=_change(totals, before),
        outcomes=Outcomes(completed=group.completed, transferred=group.transferred, voicemail=group.voicemail,
                          abandoned=group.abandoned),
        buckets=[Bucket(index=i, label=f"{i:02d}" if hourly else (first_day + timedelta(days=i)).isoformat(),
                        counts=counts,
                        handled=bucket_sums[i].completed + bucket_sums[i].transferred + bucket_sums[i].voicemail,
                        abandoned=bucket_sums[i].abandoned, seconds=bucket_sums[i].seconds)
                 for i, counts in enumerate(buckets)],
        organisations=organisations, by_weekday_hour=grid, intents=intents, departments=by_department,
        people=people,
    )
