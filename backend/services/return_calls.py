"""Return calls (#58): the missed outbound calls kept for matching, and their cleanup."""
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import CallLog, OutboundCall, Tenant
from backend.services import local_time, returning_callers
from backend.services.scheduler import Job
from telephony import staff_calls
from telephony.staff_calls import Rules

log = logging.getLogger(__name__)

KEEP = timedelta(hours=72)  # the longest window an organisation can choose
WINDOWS = (24, 48, 72)  # hours an organisation may choose


def purge_old(db: Session, now: datetime | None = None) -> int:
    """Delete outbound calls older than KEEP; returns how many went."""
    cutoff = (now or utcnow()) - KEEP
    count = db.execute(delete(OutboundCall).where(OutboundCall.started_at < cutoff)).rowcount
    db.commit()
    if count:
        log.info("Removed %d outbound call(s) older than %s", count, KEEP)
    return count


def _run(session_factory: Callable[[], Session]) -> int:
    with session_factory() as db:
        return purge_old(db)


def jobs(session_factory: Callable[[], Session]) -> list[Job]:
    return [Job("return_call_cleanup", lambda: _run(session_factory), every=timedelta(hours=1))]


EXTENSION = re.compile(r"[0-9]{1,15}")


def describe_when(started_at: datetime, tenant: Tenant, now: datetime) -> str:
    """When a call was made, as it's spoken in the organisation's own day: "this morning", "yesterday afternoon",
    "on Tuesday evening"."""
    tz = local_time.zone(tenant.time_zone or "UTC")
    start = started_at.replace(tzinfo=UTC).astimezone(tz)
    ago = (now.replace(tzinfo=UTC).astimezone(tz).date() - start.date()).days
    day = "this" if ago <= 0 else "yesterday" if ago == 1 else f"on {start.strftime('%A')}"
    part = "morning" if start.hour < 12 else "afternoon" if start.hour < 17 else "evening"
    return f"{day} {part}"


def describe_at(started_at: datetime, tenant: Tenant, now: datetime) -> str:
    """When a call was made, to the minute, for the colleague who made it (never the caller): "today at 2:20 pm",
    "yesterday at 9:05 am", "on Tuesday at 6:40 pm", on the organisation's clock."""
    tz = local_time.zone(tenant.time_zone or "UTC")
    start = started_at.replace(tzinfo=UTC).astimezone(tz)
    ago = (now.replace(tzinfo=UTC).astimezone(tz).date() - start.date()).days
    day = "today" if ago <= 0 else "yesterday" if ago == 1 else f"on {start.strftime('%A')}"
    clock = f"{start.hour % 12 or 12}:{start.minute:02d} {'am' if start.hour < 12 else 'pm'}"
    return f"{day} at {clock}"


def match(db: Session, tenant: Tenant, caller_id: str | None, now: datetime | None = None) -> dict | None:
    """The colleague who last missed-called this caller within the organisation's window, or None:
    {"extension", "when", "at", "several"}: `when` for the caller, `at` for the colleague. Staff and blocked numbers never match. An opted-out caller still does."""
    if not tenant.return_calls_enabled:
        return None
    number = returning_callers.number_of(tenant, caller_id)
    if number is None:
        return None
    rules = Rules.of({"staff_extension_length": tenant.staff_extension_length,
                      "staff_strip_prefixes": tenant.staff_strip_prefixes or [],
                      "staff_match_caller_name": tenant.staff_match_caller_name})
    if staff_calls.match(tenant.staff_directory, caller_id, rules=rules).status in returning_callers.STAFF_MATCHES:
        return None
    if returning_callers.is_blocked(db, tenant.id, number):
        return None
    now = now or utcnow()
    since = now - timedelta(hours=tenant.return_calls_window_hours or 48)
    rows = db.scalars(select(OutboundCall).where(
        OutboundCall.tenant_id == tenant.id, OutboundCall.number_e164 == number,
        OutboundCall.answered.is_(False), OutboundCall.started_at >= since)
        .order_by(OutboundCall.started_at.desc(), OutboundCall.id.desc())).all()
    # A missed call the caller has since returned (confirmed, or put through, or a message taken) is dealt with.
    handled = [c.started_at for c in db.scalars(select(CallLog).where(
        CallLog.tenant_id == tenant.id, CallLog.caller_e164 == number, CallLog.return_call_matched.is_(True),
        CallLog.started_at >= since).order_by(CallLog.started_at.desc()).limit(20))
        if (c.return_call or {}).get("confirmed") is True or (c.return_call or {}).get("outcome")]
    if handled:
        rows = [r for r in rows if r.started_at > handled[0]]
    if not rows or not EXTENSION.fullmatch(rows[0].extension):
        return None
    newest = rows[0]
    return {"extension": newest.extension, "when": describe_when(newest.started_at, tenant, now),
            "at": describe_at(newest.started_at, tenant, now), "several": any(r.extension != newest.extension for r in rows)}
