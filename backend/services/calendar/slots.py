"""Free appointment times, worked out without any I/O.

Bookable hours are wall-clock times in the organisation's time zone, so a start is made in that zone and turned into
UTC: across a daylight saving change the same 09:00 is a different UTC time, a start that doesn't exist that day
(clocks jump forward) is skipped, and one that happens twice (clocks go back) is the first. Each appointment must fit
in a bookable period; its buffers (before and after) must be clear of anything busy, but may run outside the period.
"""
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
Busy = list[tuple[datetime, datetime]]  # naive UTC


@dataclass(frozen=True)
class Rules:
    hours: dict[str, list[list[str]]]
    time_zone: str
    days_ahead: int
    min_notice_minutes: int
    step_minutes: int


@dataclass(frozen=True)
class Kind:
    minutes: int
    buffer_before: int = 0
    buffer_after: int = 0


@dataclass(frozen=True)
class Slot:
    start: datetime  # naive UTC
    end: datetime
    local_start: datetime  # aware, in the organisation's zone


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _clock(hhmm: str) -> time:
    hours, minutes = hhmm.split(":")
    return time(int(hours), int(minutes))


def _utc(local: datetime) -> datetime:
    return local.astimezone(UTC).replace(tzinfo=None)


def _exists(day: date, at: time, tz: ZoneInfo) -> datetime | None:
    """`at` on `day` in the zone, or None when the clocks skip it."""
    local = datetime.combine(day, at, tzinfo=tz)  # fold=0: the first of a repeated time
    back = local.astimezone(UTC).astimezone(tz)
    return local if back.replace(tzinfo=None) == local.replace(tzinfo=None) else None


def overlaps(start: datetime, end: datetime, busy: Busy) -> bool:
    return any(b_start < end and start < b_end for b_start, b_end in busy)


def window(rules: Rules, now: datetime) -> tuple[datetime, datetime]:
    """The UTC range slots can fall in: from now plus the notice to the end of the last bookable day."""
    tz = zone(rules.time_zone)
    today = now.replace(tzinfo=UTC).astimezone(tz).date()
    last = datetime.combine(today + timedelta(days=rules.days_ahead + 1), time(0), tzinfo=tz)
    return now + timedelta(minutes=rules.min_notice_minutes), _utc(last)


def is_bookable(rules: Rules, kind: Kind, start: datetime, now: datetime) -> bool:
    """Whether `start` (naive UTC) is one of the times free_slots could offer, busy times aside."""
    tz = zone(rules.time_zone)
    local = start.replace(tzinfo=UTC).astimezone(tz)
    return any(s.start == start for s in _candidates(rules, kind, now, only=local.date()))


def _candidates(rules: Rules, kind: Kind, now: datetime, only: date | None = None):
    tz = zone(rules.time_zone)
    earliest, _ = window(rules, now)
    today = now.replace(tzinfo=UTC).astimezone(tz).date()
    length, step = timedelta(minutes=kind.minutes), timedelta(minutes=rules.step_minutes)
    for offset in range(rules.days_ahead + 1):
        day = today + timedelta(days=offset)
        if only is not None and day != only:
            continue
        for opens, closes in sorted(rules.hours.get(DAYS[day.weekday()]) or []):
            # Walk in wall-clock time: a period's starts are on its own grid, whatever the UTC offset does.
            cursor = datetime.combine(day, _clock(opens))
            close = datetime.combine(day, _clock(closes))
            while cursor + length <= close:
                local = _exists(day, cursor.time(), tz)
                if local is not None:
                    start = _utc(local)
                    end = start + length
                    if start >= earliest:
                        yield Slot(start, end, local)
                cursor += step


def free_slots(rules: Rules, kind: Kind, busy: Busy, now: datetime, *, on: date | None = None,
               near: time | None = None, limit: int = 6) -> list[Slot]:
    """Free starts, earliest first; with `on` only that local day, and with `near` the closest to that time first."""
    before, after = timedelta(minutes=kind.buffer_before), timedelta(minutes=kind.buffer_after)
    free = [s for s in _candidates(rules, kind, now, only=on) if not overlaps(s.start - before, s.end + after, busy)]
    if near is not None and on is not None:
        target = datetime.combine(on, near)
        free.sort(key=lambda s: (abs(s.local_start.replace(tzinfo=None) - target), s.start))
    return free[:limit]
