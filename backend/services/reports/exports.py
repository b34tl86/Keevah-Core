"""Background report downloads (#49): the private folder their files live in, and the one rule for whose they are.

The folder is never served statically and never goes into a backup (services.backup.archive keeps it out)."""
import json
import logging
import secrets
from collections.abc import Callable, Collection, Iterable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Request
from sqlalchemy import ColumnElement, case, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import ReportExport, ReportTemplate, User
from backend.permissions import Cap
from backend.schemas.reports import ExportOut, ReportRequest
from backend.services import audit_service, identity
from backend.services.crypto import keyed_digest
from backend.services.reports import epoch, registry, render, templates
from backend.services.reports.audit import audit_definition, scoped_audit_filters
from backend.services.reports.filters import resolve_period
from backend.services.reports.registry import ReportContext, report_def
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
# A report with no long table (a summary) is capped by the calls it reads, so it says so
CHOOSE_ONE_ORGANISATION_CALLS = "Choose one organisation for downloads over 5,000 calls"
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


def files_of(row: ReportExport) -> list[Path]:
    """The row's file and the part file a build writes first; never creates a folder."""
    if not row.file_name:
        return []
    path = identity.data_home() / FOLDER / str(row.tenant_id) / row.file_name
    return [path, path.with_name(path.name + ".part")]


def audit_job(db: Session, row: ReportExport, action: str, **details) -> None:
    """A line about a download that no request made (the worker, the sweep, an erase): ids and counts only."""
    audit_service.record(db, action, tenant_id=row.tenant_id, actor=db.get(User, row.user_id), actor_role=None,
                         target_type="report_export", target_id=row.public_id,
                         details={"report": row.report_key, "format": row.fmt, **details})


# --- what a download doesn't outlive (S7): a day, an erase, retention, a member, an account, its template.
# Each adds to the caller's transaction and returns the files to unlink once it has committed.
TEMPLATE_DELETED = "The template for this download was deleted."


def expire_ready(db: Session, tenant_id: int, *, reason: Literal["time", "erased", "retention"],
                 started_before: datetime | None = None, now: datetime | None = None) -> list[Path]:
    """Ready downloads that must not be served any more, marked expired and audited. "time": past their 24 hours;
    "retention": covering days before `started_before`; "erased": every one (built before the erase). file_name stays,
    so the sweep still finds a file that couldn't be deleted."""
    query = select(ReportExport).where(ReportExport.tenant_id == tenant_id, ReportExport.status == READY)
    if reason == "time":
        query = query.where(ReportExport.expires_at <= (now or utcnow()))
    elif reason == "retention":
        if started_before is None:
            raise ValueError("A retention expiry needs started_before")
        query = query.where(ReportExport.period_start < started_before)
    paths: list[Path] = []
    for row in db.scalars(query):
        if row in db.deleted:  # a caller erase deletes it in this transaction: no line for a row that goes
            continue
        row.status = EXPIRED
        audit_job(db, row, "reports.export_expired", rows=row.rows, reason=reason)
        paths += files_of(row)
    return paths


SPOILED_EPOCH = -1  # never an organisation's epoch: finish refuses the build, and the job is built again


def rebuild_reaching(db: Session, tenant_id: int, *, started_before: datetime) -> int:
    """A retention purge deleted calls before `started_before`: a build running now that covers those days may have
    read them, so its epoch is spoiled. finish then refuses it, discards the file and queues the job again, as after an
    erase; the rebuild starts after the purge, so it can only read what is left. Only these jobs: bumping the
    organisation's epoch would end every ready download each hour. Returns how many."""
    return db.execute(update(ReportExport).where(
        ReportExport.tenant_id == tenant_id, ReportExport.status == RUNNING,
        ReportExport.period_start < started_before).values(epoch=SPOILED_EPOCH)
        .execution_options(synchronize_session=False)).rowcount


def _filters_of(row: ReportExport) -> dict:
    try:
        filters = json.loads(row.request_json).get("filters")
    except (TypeError, ValueError, AttributeError):
        return {}
    return filters if isinstance(filters, dict) else {}


def name_caller(db: Session, tenant_id: int, names: Callable[[dict], bool],
                template_ids: Collection[int] = ()) -> list[ReportExport]:
    """The organisation's downloads, in any status, that name a caller: their saved filters do (`names` is
    templates.caller_matcher, the one rule for that), or they rebuild through a template that does (a job on someone
    else's template stores the number masked, so only its template says whose it is)."""
    rows = db.scalars(select(ReportExport).where(ReportExport.tenant_id == tenant_id))
    return [row for row in rows if row.template_id in template_ids or names(_filters_of(row))]


def forget(db: Session, rows: Iterable[ReportExport]) -> list[Path]:
    """Delete these downloads (a caller erase: name_caller's). Returns their files, to unlink after the commit."""
    paths: list[Path] = []
    for row in rows:
        paths += files_of(row)
        db.delete(row)
    return paths


def clear_tenant(db: Session, tenant_id: int) -> int:
    """Clear history: every download of the organisation goes (its folder goes after the commit)."""
    return db.execute(delete(ReportExport).where(ReportExport.tenant_id == tenant_id)).rowcount


def _files_where(db: Session, *where: ColumnElement[bool]) -> list[Path]:
    return [path for row in db.scalars(select(ReportExport).where(*where)) for path in files_of(row)]


def files_of_membership(db: Session, membership_id: int) -> list[Path]:
    """The files of a membership's downloads, read before it goes (its rows cascade with it)."""
    return _files_where(db, ReportExport.membership_id == membership_id)


def files_of_user(db: Session, user_id: int) -> list[Path]:
    """The files of an account's downloads, read before it is deleted for good (its rows cascade with it)."""
    return _files_where(db, ReportExport.user_id == user_id)


def fail_template_jobs(db: Session, template_ids: Collection[int]) -> int:
    """A template is deleted: its waiting downloads fail, so a newer template given the same id can never be built in
    their place. A finished file stays (it was built from the template as it was). The worker's claims compare and
    set, so a job failed here while waiting stays failed; one being built is never marked ready. Returns the count."""
    if not template_ids:
        return 0
    rows = [row for row in db.scalars(select(ReportExport).where(ReportExport.template_id.in_(list(template_ids)),
                                                                 ReportExport.status.in_(ACTIVE)))
            if row not in db.deleted]  # a caller erase deletes it in this transaction: no line for a row that goes
    for row in rows:
        row.status, row.error, row.finished_at, row.file_name = FAILED, TEMPLATE_DELETED, utcnow(), None
        audit_job(db, row, "reports.export_failed", rows=row.counted_rows, reason="template_deleted")
    return len(rows)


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
    # The caller's ref from the filters as asked, not as stored: someone else's template stores the number masked
    details: dict = {"report": report_key, "format": fmt, "rows": rows,
                     "filters": scoped_audit_filters(saved.filters, scope, ctx),
                     **registry.view_details(report_def(report_key), req.filters, scope)}
    if template_id is not None:
        details["template"] = template_id
    if req.definition is not None:  # never a label
        details["definition"] = audit_definition(req.definition)
    audit_service.record_in(db, scope, "reports.export_requested", request=request, target_type="report_export",
                            target_id=job.public_id, details=details)
    db.commit()
    return job


def export_out(export: ReportExport, now: datetime) -> ExportOut:
    expired = export.status == EXPIRED or (export.status == READY and export.expires_at is not None
                                           and export.expires_at <= now)
    status = "preparing" if export.status in ACTIVE else "expired" if expired else export.status
    rows = export.rows if export.rows is not None else min(export.counted_rows, render.row_cap_for(export.fmt))
    return ExportOut(id=export.public_id, report=export.report_key, title=report_def(export.report_key).title,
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
