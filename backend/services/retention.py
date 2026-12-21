"""Data retention: each organisation can have call history deleted once it is older than a set number of days.

No period set (the default) keeps everything. Lines of who opened a call are removed after their own period. Contacts saved from calls go too, once their caller hasn't called within
the period, unless someone kept them. The scheduler runs it once an hour; each deletion is written
to the organisation's audit log.
"""
import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import AuditEvent, CallLog, Contact, Tenant, Transcript
from backend.models.contact import SOURCE_CALL
from backend.services import audit_service, call_recording
from backend.services.reports import exports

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
            recordings = db.scalars(select(CallLog.recording_name).where(
                CallLog.id.in_(ids), CallLog.recording_name.is_not(None))).all()
            db.execute(delete(Transcript).where(Transcript.call_log_id.in_(ids)))
            db.execute(delete(CallLog).where(CallLog.id.in_(ids)))
            db.commit()
            # Their recordings (#32), once the rows are gone; one the disk refuses is logged.
            call_recording.remove_later(tenant.id, recordings)()
            count += len(ids)
        if count:
            audit_service.record(db, "call_logs.purged", tenant_id=tenant.id,
                                 details={"deleted": count, "retention_days": tenant.retention_days})
            # A download covering the deleted days may hold them, in this same transaction: a build running now is
            # refused and built again, a ready one expires. The organisation's epoch stays (bumping it would end every
            # ready download each hour). The order matters: rebuild_reaching's UPDATE takes the write lock first, so a
            # build finishing now either committed before it (and is READY for expire_ready's read below) or waits
            # for this commit and fails its compare and set. Read first, and a build could be marked ready in between.
            cutoff = now - timedelta(days=tenant.retention_days)
            exports.rebuild_reaching(db, tenant.id, started_before=cutoff)
            paths = exports.expire_ready(db, tenant.id, reason="retention", started_before=cutoff)
            db.commit()
            exports.unlink_files(paths)
            deleted[tenant.id] = count
        _purge_caller_contacts(db, tenant, now)
    for tenant in db.scalars(select(Tenant).where(Tenant.activity_view_days.is_not(None))).all():
        _purge_view_lines(db, tenant, now)
    return deleted


def _purge_caller_contacts(db: Session, tenant: Tenant, now: datetime) -> int:
    """Contacts saved from calls (issue #41) whose caller hasn't called within the retention period, unless someone
    kept them (#68). Contacts an admin added or staff dialled are the organisation's own list, and stay."""
    cutoff = now - timedelta(days=tenant.retention_days)
    expired = delete(Contact).where(
        Contact.tenant_id == tenant.id, Contact.source == SOURCE_CALL, Contact.kept.is_(False),
        func.coalesce(Contact.last_called_at, Contact.created_at) < cutoff)
    count = db.execute(expired).rowcount or 0
    if count:
        audit_service.record(db, "contacts.purged", tenant_id=tenant.id,
                             details={"deleted": count, "retention_days": tenant.retention_days})
    db.commit()
    return count


VIEW_ACTIONS = ("call_logs.viewed", "call_logs.transcript_viewed")


def _purge_view_lines(db: Session, tenant: Tenant, now: datetime) -> int:
    """Delete the audit lines of who opened a call or its transcript once they are older than the organisation's
    period (#71). Every other audit line stays. Audit lines can't be changed or deleted through the ORM, so this is a
    plain table delete restricted to those two actions and this organisation."""
    days = tenant.activity_view_days
    count = db.execute(delete(AuditEvent.__table__).where(
        AuditEvent.tenant_id == tenant.id, AuditEvent.action.in_(VIEW_ACTIONS),
        AuditEvent.created_at < now - timedelta(days=days))).rowcount or 0
    if count:
        audit_service.record(db, "audit.views_purged", tenant_id=tenant.id, details={"deleted": count, "days": days})
    db.commit()
    return count


def purge_once(session_factory: Callable[[], Session]) -> dict[int, int]:
    """The hourly scheduler job. A failure propagates: the scheduler logs it and tries again next hour."""
    with session_factory() as db:
        deleted = purge_expired(db)
    if deleted:
        log.info("Data retention: deleted %s old calls across %s organisations", sum(deleted.values()), len(deleted))
    return deleted
