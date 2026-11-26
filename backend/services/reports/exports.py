"""Background report downloads (#49): the private folder their files live in, and the one rule for whose they are.

The folder is never served statically and never goes into a backup (services.backup.archive keeps it out)."""
import logging
import secrets
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException, Request
from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import ReportExport, ReportTemplate
from backend.permissions import Cap
from backend.schemas.reports import ExportOut, ReportRequest
from backend.services import audit_service, identity
from backend.services.crypto import keyed_digest
from backend.services.reports import epoch, render, templates
from backend.services.reports.audit import scoped_audit_filters
from backend.services.reports.filters import resolve_period
from backend.services.reports.registry import REPORTS, ReportContext
from backend.services.scope import OrgScope

log = logging.getLogger(__name__)

PENDING, RUNNING, READY, FAILED, EXPIRED = "pending", "running", "ready", "failed", "expired"
ACTIVE = (PENDING, RUNNING)
FOLDER = "report-exports"  # the same name as backup.archive.REPORT_EXPORTS_FOLDER
NOT_FOUND = "Download not found"

BACKGROUND_FROM = 5_000  # rows at or above this are prepared in the background (read at call time)
ALL_ORGANISATIONS_MAX = 5_000  # the most rows the all-organisations view downloads, always as a file
MAX_PER_PERSON = 2
MAX_PER_ORGANISATION = 5
MAX_ON_SERVER = 20
KEEP_FOR = timedelta(hours=24)

CHOOSE_ONE_ORGANISATION = "Choose one organisation for downloads over 5,000 rows"
TOO_MANY_YOURS = f"You already have {MAX_PER_PERSON} downloads being prepared. Wait for one to finish."
TOO_MANY_HERE = (f"This organisation already has {MAX_PER_ORGANISATION} downloads being prepared. "
                 "Try again in a few minutes.")
TOO_MANY_SERVER = "Keevah is preparing as many downloads as it can. Try again in a few minutes."


class ExportStorageError(Exception):
    """The downloads folder can't be used (a symbolic link or a file is in the way)."""


def _private_folder(path: Path) -> Path:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ExportStorageError(f"{path} isn't a folder; move it away first.")
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def exports_root() -> Path:
    home = identity.data_home()
    home.mkdir(parents=True, exist_ok=True)
    return _private_folder(home / FOLDER)


def exports_dir(tenant_id: int) -> Path:
    return _private_folder(exports_root() / str(tenant_id))


def file_path(export: ReportExport) -> Path | None:
    return exports_dir(export.tenant_id) / export.file_name if export.file_name else None


def existing_file(export: ReportExport) -> Path | None:
    """The file if it is there, found without creating any folder (a read must not make them). A symbolic link is
    never followed."""
    if not export.file_name:
        return None
    folder = identity.data_home() / FOLDER / str(export.tenant_id)
    path = folder / export.file_name
    if folder.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    return path


def new_public_id() -> str:
    return secrets.token_urlsafe(16)


def owned_by(scope: OrgScope) -> list[ColumnElement[bool]]:
    """The one rule for whose a download is: the organisation, the person and the membership they asked through.
    Nothing else decides this (EX-16: one operator never sees another's)."""
    return [ReportExport.tenant_id == scope.tenant_id, ReportExport.user_id == scope.user.id,
            ReportExport.membership_id.is_(None) if scope.membership_id is None
            else ReportExport.membership_id == scope.membership_id]


def scope_fingerprint(scope: OrgScope) -> str:
    """The access that shapes a file. If it changes before the file is built, the download is refused (it never widens)."""
    departments = "*" if scope.departments is None else ",".join(sorted(scope.departments))
    return keyed_digest("report-export-access", scope.tenant_id, scope.user.id, scope.membership_id, departments,
                        Cap.CALLS_VIEW in scope.caps)


def own_export(db: Session, scope: OrgScope, public_id: str) -> ReportExport:
    """The download `public_id` if it is this person's in this organisation; otherwise a 404, saying nothing more."""
    export = db.scalar(select(ReportExport).where(ReportExport.public_id == public_id, *owned_by(scope)))
    if export is None:
        raise HTTPException(404, NOT_FOUND)
    return export


def unlink_files(paths: Iterable[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Couldn't delete the download file %s (%s)", path.name, exc.strerror or type(exc).__name__)


def remove_tenant_exports(tenant_id: int) -> None:
    import shutil

    try:
        folder = exports_root() / str(tenant_id)
        if folder.is_symlink():
            folder.unlink()
        elif folder.exists():
            shutil.rmtree(folder)
    except (OSError, ExportStorageError) as exc:
        log.warning("Couldn't delete an organisation's download files in %s (%s)", FOLDER,
                    getattr(exc, "strerror", None) or type(exc).__name__)


# --- asking for a download
def _active_counts(db: Session, scope: OrgScope) -> tuple[int, int, int]:
    """Active jobs for this person, for this organisation and on the server, in one query."""
    def count_where(condition: ColumnElement[bool]):
        return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)

    person, organisation, server = db.execute(select(
        count_where(ReportExport.user_id == scope.user.id),
        count_where(ReportExport.tenant_id == scope.tenant_id),
        func.count(),
    ).where(ReportExport.status.in_(ACTIVE))).one()
    return int(person), int(organisation), int(server)


def pinned(req: ReportRequest, ctx: ReportContext) -> tuple[ReportRequest, datetime]:
    """The request with a relative range turned into the days it means today (decision 2), and the period's UTC start,
    so a job built later still covers the days that were asked for."""
    period = resolve_period(req.filters, ctx.time_zone, ctx.today)
    filters = req.filters.model_copy(update={"range": "custom", "date_from": period.first_day,
                                             "date_to": period.last_day})
    return req.model_copy(update={"filters": filters}), period.start


def _as_seen(db: Session, scope: OrgScope, template_id: int, saved: ReportRequest,
             ctx: ReportContext) -> ReportRequest:
    """A template job stores the filters as the requester may see them: someone else's template narrowed to their
    departments with the caller number masked (templates.filters_for), never the owner's number. Only the pinned days,
    the organisation and the masking choice are kept from the request: the job rebuilds through the template anyway."""
    template = db.get(ReportTemplate, template_id)
    if template is None or templates.is_owner(scope, template):
        return saved
    asked = saved.filters
    seen = templates.filters_for(scope, template, ctx.people_departments).model_copy(update={
        "range": asked.range, "date_from": asked.date_from, "date_to": asked.date_to, "tenant_id": asked.tenant_id,
        "mask_numbers": asked.mask_numbers})
    return saved.model_copy(update={"filters": seen})


def _waiting(db: Session, scope: OrgScope, request_hash: str) -> ReportExport | None:
    return db.scalar(select(ReportExport).where(
        ReportExport.tenant_id == scope.tenant_id, ReportExport.user_id == scope.user.id,
        ReportExport.request_hash == request_hash, ReportExport.status.in_(ACTIVE)))


def request_export(db: Session, scope: OrgScope, report_key: str, req: ReportRequest, ctx: ReportContext, fmt: str,
                   rows: int, *, request: Request | None, template_id: int | None = None) -> ReportExport:
    """Queue a download in the requester's scope, or answer the identical one already waiting. The caps are checked
    under the database's write lock, so two requests arriving together can't both pass one (S9)."""
    saved, period_start = pinned(req, ctx)
    if template_id is not None:
        saved = _as_seen(db, scope, template_id, saved, ctx)
    request_json = saved.model_dump_json()
    fingerprint = scope_fingerprint(scope)
    # The membership and the access are in the hash: after an access change the same request is a new job, never the
    # stale one (which fails when the worker reaches it)
    request_hash = keyed_digest("report-export", scope.tenant_id, scope.user.id, scope.membership_id, fingerprint,
                                report_key, template_id, fmt, request_json)
    db.commit()  # ends anything the request opened
    db.connection().exec_driver_sql("BEGIN IMMEDIATE")  # the lock; held for a few small statements only
    existing = _waiting(db, scope, request_hash)
    if existing is not None:
        db.commit()
        return existing
    person, organisation, server = _active_counts(db, scope)
    for over, message in ((person >= MAX_PER_PERSON, TOO_MANY_YOURS),
                          (organisation >= MAX_PER_ORGANISATION, TOO_MANY_HERE),
                          (server >= MAX_ON_SERVER, TOO_MANY_SERVER)):
        if over:
            db.rollback()
            raise HTTPException(429, message)
    job = ReportExport(
        public_id=new_public_id(), tenant_id=scope.tenant_id, user_id=scope.user.id,
        membership_id=scope.membership_id, report_key=report_key, template_id=template_id, fmt=fmt,
        request_json=request_json, request_hash=request_hash, fingerprint=fingerprint,
        mask_forced=False, period_start=period_start, counted_rows=rows)
    db.add(job)
    try:
        db.flush()
    except IntegrityError:  # the same request got in first (the waiting-row index)
        db.rollback()
        winner = _waiting(db, scope, request_hash)
        if winner is None:
            raise
        return winner
    details: dict = {"report": report_key, "format": fmt, "rows": rows,
                     "filters": scoped_audit_filters(saved.filters, scope, ctx)}
    if template_id is not None:
        details["template"] = template_id
    audit_service.record_in(db, scope, "reports.export_requested", request=request, target_type="report_export",
                            target_id=job.public_id, details=details)
    db.commit()
    return job


def export_out(export: ReportExport, now: datetime) -> ExportOut:
    expired = export.status == EXPIRED or (export.status == READY and export.expires_at is not None
                                           and export.expires_at <= now)
    status = "preparing" if export.status in ACTIVE else "expired" if expired else export.status
    rows = export.rows if export.rows is not None else min(export.counted_rows, render.row_cap_for(export.fmt))
    return ExportOut(id=export.public_id, report=export.report_key, title=REPORTS[export.report_key].title,
                     format=export.fmt, status=status, rows=rows, truncated=export.truncated,
                     created_at=export.created_at, expires_at=export.expires_at, error=export.error)


# --- listing and fetching
NOT_READY = "This download isn't ready yet"
NOT_PREPARED = "This download couldn't be prepared"
EXPIRED_MESSAGE = "This download has expired. Download the report again."
ACCESS_CHANGED = "Your access has changed since this download was prepared"


def list_own(db: Session, scope: OrgScope, limit: int = 20) -> list[ReportExport]:
    """This person's newest downloads in this organisation (the same ownership rule as everywhere else)."""
    return list(db.scalars(select(ReportExport).where(*owned_by(scope))
                           .order_by(ReportExport.created_at.desc(), ReportExport.id.desc()).limit(limit)))


def ready_file(db: Session, scope: OrgScope, export: ReportExport, *, request: Request | None = None) -> Path:
    """The path of a finished download's file, once access is re-checked as it is now. The path comes only from the
    stored record. Never serves a file that was built before an erase, or under access the person no longer has."""
    if scope.tenant is not None and not scope.tenant.is_active:
        raise HTTPException(410, ACCESS_CHANGED)
    if export.status in ACTIVE:
        raise HTTPException(409, NOT_READY)
    if export.status == FAILED:
        raise HTTPException(409, NOT_PREPARED)
    if export.status == EXPIRED or (export.expires_at is not None and export.expires_at <= utcnow()):
        raise HTTPException(410, EXPIRED_MESSAGE)
    path = existing_file(export)
    if path is None:
        export.status = EXPIRED
        audit_service.record_in(db, scope, "reports.export_expired", request=request, target_type="report_export",
                                target_id=export.public_id,
                                details={"report": export.report_key, "format": export.fmt, "rows": export.rows,
                                         "reason": "missing"})
        db.commit()
        raise HTTPException(410, EXPIRED_MESSAGE)
    if export.epoch != epoch.current(db, export.tenant_id):
        raise HTTPException(410, EXPIRED_MESSAGE)  # an erase happened after the file was built
    if export.fingerprint != scope_fingerprint(scope):
        raise HTTPException(410, ACCESS_CHANGED)
    return path
