"""Erase an organisation's history ("Clear history"), or the organisation itself ("Remove organisation"), for good.

Both are super admin only, and each leaves one line in the audit log, which has no foreign key to tenants and so
outlives what it describes. Clear history leaves the organisation's earlier audit lines as they are; Remove keeps
what each says happened, who did it, when and to what, but blanks its details (names, addresses, numbers, the
reasons). Copies in earlier nightly backups go once the last BACKUP_KEEP backups have been replaced.

Rows go first, in one transaction. Files are deleted only after the commit, best-effort with errors logged: a failed
commit must never lose the files of rows that still exist. A leftover file is harmless; a leftover row isn't.

Every table with a tenant_id is covered (tests/test_org_erasure.py finds them from the models, so a new one is
checked too). Where a foreign key to the tenant cascades, the cascade deletes the rows: SQLite only does that with
PRAGMA foreign_keys on (backend/database.py), so a connection without it is refused before anything is erased.
"""
import json
import logging
import shutil
from pathlib import Path

from cryptography.fernet import InvalidToken
from fastapi import Request
from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import (
    AuditEvent,
    CallLog,
    CallTally,
    CallTallyBreakdown,
    Contact,
    Incident,
    KnowledgeChunk,
    KnowledgePage,
    KnowledgeQuestion,
    KnowledgeSource,
    Membership,
    OutboundCall,
    Tenant,
    TestCall,
    User,
    UserRole,
    WebhookDelivery,
)
from backend.services import ai_models, ai_notice, audit_service, call_recording, system_status, waiting_audio
from backend.services.crypto import decrypt_value
from backend.services.reports import epoch, exports
from backend.services.reports.templates import remove_with_caller_numbers

log = logging.getLogger(__name__)

DEAD_LETTERS = "*.json.enc"  # the telephony service's unsaved call records (telephony/call_session.py)


class StillActive(Exception):
    """An organisation that is switched on can't be removed."""


def clear_history(db: Session, tenant: Tenant, actor: User, *, request: Request | None = None) -> dict[str, int]:
    """Erase the organisation's calls (with their transcripts), messages to return (voicemail calls), "Couldn't
    answer" questions, usage figures, test calls, unsaved call records, call recordings and report downloads.
    Its settings, people, knowledge and incidents stay. Returns what was erased, by kind."""
    _require_cascades(db)
    tenant_id = tenant.id
    dead_letters = _dead_letters(tenant_id)
    recordings = list(db.scalars(select(CallLog.recording_name).where(CallLog.tenant_id == tenant_id,
                                                                      CallLog.recording_name.is_not(None))))
    try:
        erased = {
            "calls": _delete(db, CallLog, tenant_id),  # voicemails too; transcripts cascade with their call
            "questions": _delete(db, KnowledgeQuestion, tenant_id),
            "usage_hours": _delete(db, CallTally, tenant_id),
            "test_calls": _delete(db, TestCall, tenant_id),
            "dead_letters": len(dead_letters),
        }
        _delete(db, CallTallyBreakdown, tenant_id)  # usage too: the counts by intent and department
        _delete(db, WebhookDelivery, tenant_id)  # webhook deliveries carry the calls' details (#40)
        _delete(db, OutboundCall, tenant_id)  # missed outbound calls carry callers' numbers (#58)
        erased["report_templates"] = remove_with_caller_numbers(db, tenant_id)  # templates that save a caller number
        erased["report_downloads"] = exports.clear_tenant(db, tenant_id)  # their files go after the commit
        epoch.bump(db, tenant_id)  # a download being built now is never marked ready
        audit_service.record(db, "tenant.history_cleared", actor=actor, actor_role="super_admin", request=request,
                             tenant_id=tenant_id,
                             target_type="tenant", target_id=tenant_id, details={"erased": erased})
        db.commit()
    except BaseException:
        db.rollback()
        raise
    _unlink(dead_letters, "unsaved call record")
    call_recording.remove_later(tenant_id, recordings)()  # its calls' recordings (#32); not those of calls since
    exports.remove_tenant_exports(tenant_id)
    return erased


def remove(db: Session, tenant: Tenant, actor: User, *, request: Request | None = None) -> dict[str, int]:
    """Erase the organisation and everything about it: every row with its tenant_id (its memberships, the accounts
    of people in no other organisation with their sessions, codes and two-step factors, its calls, knowledge,
    incidents...), its knowledge files, its waiting audio, its call recordings, its AI notice recording and its
    unsaved call records.
    Its audit lines stay, with their details blanked. Only once it is switched off. An account that also belongs
    to another organisation stays, and so does every operator's; platform-wide settings are never touched.
    erased["users"] counts the accounts deleted, erased["memberships"] the memberships."""
    if tenant.is_active:
        raise StillActive
    _require_cascades(db)
    tenant_id, name = tenant.id, tenant.name
    notice_audio = _notice_audio(db, tenant)
    dead_letters = _dead_letters(tenant_id)
    try:
        erased = {
            "calls": _count(db, CallLog, tenant_id),
            "questions": _count(db, KnowledgeQuestion, tenant_id),
            "usage_hours": _count(db, CallTally, tenant_id),
            "test_calls": _count(db, TestCall, tenant_id),
            "dead_letters": len(dead_letters),
            "users": 0,
            "memberships": _count(db, Membership, tenant_id),
            "knowledge_sources": _count(db, KnowledgeSource, tenant_id),
            "incidents": _count(db, Incident, tenant_id),
            "contacts": _count(db, Contact, tenant_id),
        }
        erased["users"] = _remove_people(db, tenant_id)
        # No foreign key to tenants on these two (their source's cascade would take most of them anyway).
        _delete(db, KnowledgeChunk, tenant_id)
        _delete(db, KnowledgePage, tenant_id)
        # Everything else cascades from the tenant row: memberships, calls (and transcripts), usage, incidents,
        # knowledge sources, questions, test calls, contacts and dial-out PINs.
        # Still off as it is deleted, whatever the copy in hand says: switched back on meanwhile, nothing goes.
        if db.execute(delete(Tenant).where(Tenant.id == tenant_id, Tenant.is_active.is_(False))).rowcount != 1:
            raise StillActive
        _blank_audit_details(db, tenant_id)
        audit_service.record(db, "tenant.removed", actor=actor, actor_role="super_admin", request=request,
                             tenant_id=tenant_id,
                             target_type="tenant", target_id=tenant_id,
                             details={"name": name, "id": tenant_id, "erased": erased})
        db.commit()
    except BaseException:
        db.rollback()
        raise
    _remove_folder(_knowledge_folder(tenant_id))
    waiting_audio.remove_organisation(tenant_id)
    call_recording.remove_organisation(tenant_id)
    _unlink([notice_audio] if notice_audio else [], "AI notice recording")
    _unlink(dead_letters, "unsaved call record")
    exports.remove_tenant_exports(tenant_id)  # its rows went with the tenant row
    return erased


def next_tenant_id(db: Session) -> int:
    """The id for a new organisation: one no organisation ever had. SQLite would otherwise hand out a removed
    organisation's id again (the highest one, once its row is gone), and the new organisation would inherit what
    still carries it: the removed one's audit trail, phone routes that set its TENANT_ID, late call records. Every
    removal leaves a line in the audit log under its id, and the audit log is never purged."""
    highest = max(db.scalar(select(func.max(Tenant.id))) or 0, db.scalar(select(func.max(AuditEvent.tenant_id))) or 0)
    return highest + 1


# ------------------------------------------------------------------ rows


def _require_cascades(db: Session) -> None:
    if db.get_bind().dialect.name == "sqlite" and db.execute(text("PRAGMA foreign_keys")).scalar() != 1:
        raise RuntimeError("SQLite foreign keys are off on this connection; nothing was erased")


def _count(db: Session, model, tenant_id: int) -> int:
    return db.scalar(select(func.count()).select_from(model).where(model.tenant_id == tenant_id))


def _delete(db: Session, model, tenant_id: int) -> int:
    return db.execute(delete(model).where(model.tenant_id == tenant_id)).rowcount


def _remove_people(db: Session, tenant_id: int) -> int:
    """Delete the accounts that belong to this organisation alone (with their sessions, codes, factors and sign-in
    challenges, which cascade): no membership anywhere else, and never an operator. Every other account that still
    names it in users.tenant_id stops naming it, so the tenant row's cascade can't take an account another
    organisation still has. Returns how many accounts were deleted."""
    here = select(Membership.user_id).where(Membership.tenant_id == tenant_id)
    elsewhere = select(Membership.user_id).where(Membership.tenant_id != tenant_id)
    sole = list(db.scalars(select(User.id).where(
        or_(User.id.in_(here), User.tenant_id == tenant_id),
        User.id.not_in(elsewhere),
        User.role != UserRole.super_admin)))
    if sole:
        db.execute(delete(User).where(User.id.in_(sole)))
    db.execute(update(User).where(User.tenant_id == tenant_id).values(tenant_id=None))
    return len(sole)


def _blank_audit_details(db: Session, tenant_id: int) -> None:
    """The removed organisation's earlier audit lines keep what happened, who did it, when and to what; what they
    said about it (names, addresses, numbers, reasons) goes. The one change ever made to an audit line, so it's a
    Core UPDATE on the table: the ORM listeners in models/audit.py refuse updates to AuditEvent rows, on purpose,
    and nothing else may bypass them. Details become {} (the column's own "no details", as the API and the audit
    page expect a dict). It runs before the removal's own line is written, which keeps its details."""
    table = AuditEvent.__table__
    db.execute(update(table).where(table.c.tenant_id == tenant_id).values(details={}))


# ------------------------------------------------------------------ files (deleted after the commit)


def _dead_letters(tenant_id: int) -> list[Path]:
    """The unsaved call records that belong to this organisation. Each is sealed with the database key and says
    whose it is; one that can't be read is left alone (it isn't known to be this organisation's)."""
    folder = system_status.FAILED_INGEST_DIR
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.glob(DEAD_LETTERS)):
        try:
            owner = json.loads(decrypt_value(path.read_text(encoding="utf-8")))["tenant_id"]
        except (OSError, InvalidToken, ValueError, KeyError, TypeError):
            log.warning("Left an unreadable unsaved call record alone: %s", path.name)
            continue
        if type(owner) is int and owner == tenant_id:  # not True: True == 1 in Python
            found.append(path)
    return found


def _notice_audio(db: Session, tenant: Tenant) -> Path | None:
    """The recording of the notice the organisation's calls open with now; None when another organisation's calls
    open with the very same one (same wording, name and voice: one file serves both)."""
    model = ai_models.get_models(db).live_model
    key = ai_notice.for_tenant(tenant, model).key
    others = db.scalars(select(Tenant).where(Tenant.id != tenant.id))
    if any(ai_notice.for_tenant(other, model).key == key for other in others):
        return None
    return ai_notice.path(key)


def _knowledge_folder(tenant_id: int) -> Path | None:
    if not settings.knowledge_dir.strip():  # never the working directory itself
        return None
    return Path(settings.knowledge_dir) / str(int(tenant_id))


def _remove_folder(folder: Path | None) -> None:
    if folder is None or not folder.exists():
        return
    try:
        shutil.rmtree(folder)  # refuses a symbolic link rather than following it
    except OSError as exc:
        log.warning("Couldn't delete a removed organisation's knowledge files in %s (%s)", folder,
                    exc.strerror or type(exc).__name__)


def _unlink(paths: list[Path], what: str) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Couldn't delete the %s %s (%s)", what, path.name, exc.strerror or type(exc).__name__)
