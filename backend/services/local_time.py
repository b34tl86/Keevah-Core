"""An organisation's own calendar. "Today" and date filters follow its time zone, not the server's.

Timestamps are stored as naive UTC. Super admins look across every organisation, so they work in UTC.
"""
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.models import User, UserRole


def _now() -> datetime:
    return datetime.now(UTC)


def zone_name(user: User) -> str:
    if user.role == UserRole.super_admin or user.tenant is None:
        return "UTC"
    return user.tenant.time_zone or "UTC"


def zone(name: str) -> ZoneInfo:
    # Same fallback as telephony/hours.py _zone(); the telephony service doesn't import the backend.
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")  # a zone this server doesn't know must not break the dashboard


def user_zone(user: User) -> ZoneInfo:
    return zone(zone_name(user))


def today(tz: ZoneInfo) -> date:
    return _now().astimezone(tz).date()


def start_of_day(day: date, tz: ZoneInfo) -> datetime:
    """Local midnight at the start of `day`, as the naive UTC the database stores."""
    try:
        return datetime.combine(day, time(), tz).astimezone(UTC).replace(tzinfo=None)
    except OverflowError:  # 1 January of year 1 in a zone ahead of UTC
        return datetime.min


def day_bounds(date_from: date | None, date_to: date | None, tz: ZoneInfo) -> tuple[datetime | None, datetime | None]:
    """[start, end) in stored UTC for an inclusive range of local calendar days; None leaves that end open."""
    start = start_of_day(date_from, tz) if date_from else None
    end = None
    if date_to:
        end = datetime.max if date_to == date.max else start_of_day(date_to + timedelta(days=1), tz)
    return start, end
