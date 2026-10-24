"""Opening hours: is an organisation's office open right now, in its own time zone, and when does it reopen?

Hours come from the organisation's settings as {"mon": [["09:00", "18:00"]], ...}; a day that is
missing or empty is closed, and no hours at all means always open (the behaviour before hours existed).
"""
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # datetime.weekday() order
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
OpeningHours = dict[str, list[list[str]]]


@dataclass(frozen=True)
class OfficeStatus:
    open: bool
    local_now: datetime
    reopens: str | None  # "today at 14:00", "tomorrow at 09:00", "Sunday at 09:00", "next Monday at 09:00"


def _now() -> datetime:
    return datetime.now(UTC)


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")  # a bad zone must never break a call


def _clock(hhmm: str) -> time:
    hours, minutes = hhmm.split(":")
    return time(int(hours), int(minutes))


def office_status(hours: OpeningHours | None, time_zone: str | None, now: datetime | None = None) -> OfficeStatus:
    local = (now or _now()).astimezone(_zone(time_zone))
    if not hours:
        return OfficeStatus(True, local, None)
    today = sorted(hours.get(DAYS[local.weekday()]) or [])
    if any(_clock(start) <= local.time() < _clock(end) for start, end in today):
        return OfficeStatus(True, local, None)
    for offset in range(8):
        day = local + timedelta(days=offset)
        for start, _end in sorted(hours.get(DAYS[day.weekday()]) or []):
            if offset == 0 and _clock(start) <= local.time():
                continue
            when = ("today" if offset == 0 else "tomorrow" if offset == 1
                    else f"next {DAY_NAMES[day.weekday()]}" if offset == 7 else DAY_NAMES[day.weekday()])
            return OfficeStatus(False, local, f"{when} at {start}")
    return OfficeStatus(False, local, None)  # hours are set but no day has any


def office_note(hours: OpeningHours | None, time_zone: str | None, now: datetime | None = None) -> str:
    """What the AI is told at the start of each call: it has no clock, and must not transfer when closed."""
    status = office_status(hours, time_zone, now)
    local = status.local_now
    note = (f"The current local date and time is {local:%A} {local.day} {local:%B %Y}, {local:%H:%M} "
            f"({local.tzinfo}).")
    if not status.open:
        reopens = f" It reopens {status.reopens}." if status.reopens else ""
        note += (f" The office is closed right now.{reopens} Nobody can take a transferred call: offer to take a "
                 "message, and tell the caller when the office reopens.")
    return note
