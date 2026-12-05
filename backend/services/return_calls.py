"""Return calls (#58): the missed outbound calls kept for matching, and their cleanup."""
import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import OutboundCall
from backend.services.scheduler import Job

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
