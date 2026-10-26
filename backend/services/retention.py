"""Data retention: each organisation can have call history deleted once it is older than a set number of days.

No period set (the default) keeps everything. The scheduler runs it once an hour; each deletion is written
to the organisation's audit log.
"""
import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import CallLog, Tenant, Transcript
from backend.services import audit_service

log = logging.getLogger(__name__)

# Calls deleted per transaction. SQLite has one writer, so short transactions let calls that finish
# during a long first purge still be saved.
BATCH_SIZE = 500


def purge_expired(db: Session, now: datetime | None = None) -> dict[int, int]:
    """Delete call logs, with their transcripts, past each organisation's retention period.

    Returns {tenant_id: calls deleted} for the organisations that lost any.
    """
    now = now or utcnow()
    deleted: dict[int, int] = {}
    for tenant in db.scalars(select(Tenant).where(Tenant.retention_days.is_not(None))).all():
        expired = select(CallLog.id).where(
            CallLog.tenant_id == tenant.id, CallLog.started_at < now - timedelta(days=tenant.retention_days))
        count = 0
        while ids := db.scalars(expired.limit(BATCH_SIZE)).all():
            db.execute(delete(Transcript).where(Transcript.call_log_id.in_(ids)))
            db.execute(delete(CallLog).where(CallLog.id.in_(ids)))
            db.commit()
            count += len(ids)
        if count:
            audit_service.record(db, "call_logs.purged", tenant_id=tenant.id,
                                 details={"deleted": count, "retention_days": tenant.retention_days})
            db.commit()
            deleted[tenant.id] = count
    return deleted


def purge_once(session_factory: Callable[[], Session]) -> dict[int, int]:
    """The hourly scheduler job. A failure propagates: the scheduler logs it and tries again next hour."""
    with session_factory() as db:
        deleted = purge_expired(db)
    if deleted:
        log.info("Data retention: deleted %s old calls across %s organisations", sum(deleted.values()), len(deleted))
    return deleted
