"""The background download worker (#49): take the oldest waiting job, check the requester's access, build the file in
the render pool, mark it ready only if no erase happened meanwhile, email the requester, and recover after a restart.

Builds run strictly one at a time: `work` is a single loop and the pool has one child. The bookkeeping runs in a
thread, one at a time and never while a build is awaited, so a long build holds no thread of the web server."""
import asyncio
import html
import logging
import secrets
import shutil
import stat
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import TypeVar

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from backend.database import utcnow
from backend.models import ReportExport, Tenant
from backend.services import email_service, identity, public_links
from backend.services.reports import epoch, exports
from backend.services.reports.refusals import CustomRefused
from backend.services.reports.registry import report_def
from backend.services.reports.render import AccessChanged, RenderOutcome, RenderSpec, load_scope, row_cap_for
from backend.services.reports.templates import TemplateRefused
from backend.services.reports.worker import PoolStopped, RenderCrashed, RenderPool, RenderTimeout
from backend.services.scheduler import Job

log = logging.getLogger(__name__)

IDLE_SECONDS = 2
MAX_ATTEMPTS = 2

ACCESS_CHANGED_WAITING = "Your access changed before this download was ready."
FAILED_ERROR = "This download couldn't be prepared. Try again."
FAILED_TIMEOUT = "This download took too long to prepare. Narrow the filters and try again."
FAILED_RESTART = "This download stopped when Keevah restarted. Try again."

FORMAT_NAMES = {"pdf": "PDF", "xlsx": "Excel", "csv": "CSV"}

# The ready email's SMTP send: its own thread, so a slow mail server never holds the default pool (Q16)
_EMAIL_THREAD = ThreadPoolExecutor(max_workers=1, thread_name_prefix="report-email")

T = TypeVar("T")


@dataclass(frozen=True)
class Claimed:
    export_id: int
    public_id: str
    spec: RenderSpec
    out_path: Path


def _with_session(session_factory: sessionmaker, fn: Callable[..., T], *args, **kwargs) -> T:
    with session_factory() as db:
        return fn(db, *args, **kwargs)


def _part(path: Path) -> Path:
    return path.with_name(path.name + ".part")


def _fail_row(db: Session, row: ReportExport, message: str, reason: str) -> None:
    """Failed for good, in plain words, audited and committed; its files go."""
    files = exports.files_of(row)
    row.status, row.error, row.finished_at = exports.FAILED, message, utcnow()
    row.file_name = None
    exports.audit_job(db, row, "reports.export_failed", reason=reason,
                      rows=row.rows if row.rows is not None else row.counted_rows)
    db.commit()
    exports.unlink_files(files)


# --- one round
def _fail_left_running(db: Session) -> None:
    """Only one loop builds, so when it is about to claim nothing may be running: a row still running was left by a
    round that failed after its build (a locked database, say). It fails, so it frees its place under the caps."""
    for row in list(db.scalars(select(ReportExport).where(ReportExport.status == exports.RUNNING))):
        _fail_row(db, row, FAILED_ERROR, "error")


def claim_next(db: Session) -> Claimed | None:
    """The oldest waiting job, marked running, if its requester's access is still what it was asked in. A job whose
    access changed fails here, before anything is built, and the next is taken."""
    _fail_left_running(db)
    while True:
        row = db.scalar(select(ReportExport).where(ReportExport.status == exports.PENDING)
                        .order_by(ReportExport.created_at, ReportExport.id).limit(1))
        if row is None:
            return None
        try:
            scope = load_scope(db, tenant_id=row.tenant_id, user_id=row.user_id, membership_id=row.membership_id)
        except AccessChanged:
            scope = None
        if scope is None or exports.scope_fingerprint(scope) != row.fingerprint:
            _fail_row(db, row, ACCESS_CHANGED_WAITING, "access_changed")
            continue
        file_name = f"{secrets.token_hex(16)}.{row.fmt}"  # random: never a report or template name
        try:
            out_path = exports.exports_dir(row.tenant_id) / file_name
        except (exports.ExportStorageError, OSError):
            log.exception("The downloads folder can't be used")
            _fail_row(db, row, FAILED_ERROR, "storage")
            continue
        current = epoch.current(db, row.tenant_id)
        # Compare and set: a job another writer changed meanwhile (failed when its template went) is never revived
        claimed = db.execute(
            update(ReportExport).where(ReportExport.id == row.id, ReportExport.status == exports.PENDING)
            .values(status=exports.RUNNING, attempts=ReportExport.attempts + 1, epoch=current, file_name=file_name,
                    started_at=utcnow())
            .execution_options(synchronize_session=False))
        if claimed.rowcount != 1:
            db.rollback()
            continue
        db.commit()
        spec = RenderSpec(tenant_id=row.tenant_id, user_id=row.user_id, membership_id=row.membership_id,
                          report_key=row.report_key, template_id=row.template_id, request_json=row.request_json,
                          fmt=row.fmt, row_cap=row_cap_for(row.fmt), epoch=current, mask_forced=row.mask_forced,
                          fingerprint=row.fingerprint)
        return Claimed(export_id=row.id, public_id=row.public_id, spec=spec, out_path=out_path)


def finish(db: Session, claimed: Claimed, outcome: RenderOutcome) -> bool:
    """Ready, in one statement, only while the job is still running and no erase happened since it began. Otherwise
    the file goes and a job still running waits to be built again (a rebuild isn't an attempt, decision 7)."""
    now = utcnow()
    size = claimed.out_path.stat().st_size
    current_epoch = (select(Tenant.report_epoch).where(Tenant.id == ReportExport.tenant_id)
                     .correlate(ReportExport).scalar_subquery())
    marked = db.execute(
        update(ReportExport)
        .where(ReportExport.id == claimed.export_id, ReportExport.status == exports.RUNNING,
               ReportExport.epoch == current_epoch)
        .values(status=exports.READY, rows=outcome.rows, truncated=outcome.truncated, size_bytes=size,
                finished_at=now, expires_at=now + exports.KEEP_FOR)
        .execution_options(synchronize_session=False))
    if marked.rowcount == 1:
        row = db.get(ReportExport, claimed.export_id, populate_existing=True)
        exports.audit_job(db, row, "reports.export_ready", rows=outcome.rows, truncated=outcome.truncated,
                          **({"caller_ref": outcome.caller_ref} if outcome.caller_ref else {}))
        db.commit()
        return True
    db.rollback()
    exports.unlink_files([claimed.out_path, _part(claimed.out_path)])
    row = db.get(ReportExport, claimed.export_id, populate_existing=True)
    if row is not None and row.status == exports.RUNNING:
        row.status, row.attempts, row.file_name, row.started_at = exports.PENDING, row.attempts - 1, None, None
        db.commit()
    return False


def fail(db: Session, claimed: Claimed, message: str, reason: str, *, retry: bool = False) -> None:
    """A build that didn't finish: waiting again when it may be retried, otherwise failed in plain words. Its part
    file and file go either way. A job no longer running (removed, or failed by an erase) is only tidied."""
    exports.unlink_files([claimed.out_path, _part(claimed.out_path)])
    row = db.get(ReportExport, claimed.export_id)
    if row is None or row.status != exports.RUNNING:
        return
    if retry and row.attempts < MAX_ATTEMPTS:
        row.status, row.file_name, row.started_at = exports.PENDING, None, None
        db.commit()
        return
    _fail_row(db, row, message, reason)


# --- the ready email
def notify_ready(db: Session, export_id: int) -> bool:
    """Tell the requester their download is ready: only them, only a sign-in link, no file and no caller data (S8).
    Their access is checked again first (S2); nothing is sent when it changed or the email server isn't encrypted."""
    row = db.get(ReportExport, export_id)
    if row is None or row.status != exports.READY:
        return False
    try:
        scope = load_scope(db, tenant_id=row.tenant_id, user_id=row.user_id, membership_id=row.membership_id)
    except AccessChanged:
        return False
    if exports.scope_fingerprint(scope) != row.fingerprint or row.epoch != epoch.current(db, row.tenant_id):
        return False
    tenant, user = scope.tenant, scope.user
    config = email_service.resolve_smtp_config(db, tenant)
    if config is None or not email_service.is_encrypted(config):
        return False
    title, fmt_name, rows = report_def(row.report_key).title, FORMAT_NAMES[row.fmt], row.rows or 0
    link = public_links.public_url("/reports#downloads")
    subject = email_service.clean_subject(f"[{tenant.name}] Your {title} download is ready")
    text = (f"Your {title} download for {tenant.name} ({fmt_name}, {rows:,} rows) is ready.\n\n"
            + (f"Open Downloads in Keevah to save it: {link}\n" if link
               else "Open Reports in Keevah and find it under Downloads.\n")
            + "It's kept for 24 hours.\n")
    e = html.escape
    html_body = (f"<p>Your {e(title)} download for {e(tenant.name)} ({e(fmt_name)}, {rows:,} rows) is ready.</p>"
                 + (f'<p>Open Downloads in Keevah to save it: <a href="{e(link)}">{e(link)}</a></p>' if link
                    else f"<p>{e('Open Reports in Keevah and find it under Downloads.')}</p>")
                 + "<p>It&#x27;s kept for 24 hours.</p>")
    sent, _ = email_service.send_email_sync(config, user.email, subject, text, html_body)
    return sent


async def _notify(session_factory: sessionmaker, export_id: int) -> None:
    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(_EMAIL_THREAD, partial(_with_session, session_factory, notify_ready, export_id))
    except Exception:
        log.exception("Couldn't send a download's ready email")  # the Downloads list still shows it


# --- the loop
async def run_next(session_factory: sessionmaker, pool: RenderPool) -> bool:
    """One job, start to finish. False when there was nothing to do."""
    if not pool.started:
        return False
    claimed = await asyncio.to_thread(_with_session, session_factory, claim_next)
    if claimed is None:
        return False
    try:
        outcome = await pool.run(claimed.spec, claimed.out_path)
    except AccessChanged:
        await asyncio.to_thread(_with_session, session_factory, fail, claimed, ACCESS_CHANGED_WAITING,
                                "access_changed")
    except CustomRefused as refusal:  # a custom report they can no longer run as defined: its own words, no retry
        await asyncio.to_thread(_with_session, session_factory, fail, claimed, refusal.detail, "refused")
    except TemplateRefused as refusal:  # Q9: the template's own words, never a wider build
        await asyncio.to_thread(_with_session, session_factory, fail, claimed, refusal.detail or FAILED_ERROR,
                                "template_refused")
    except RenderTimeout:
        await asyncio.to_thread(_with_session, session_factory, fail, claimed, FAILED_TIMEOUT, "timeout")
    except RenderCrashed:
        await asyncio.to_thread(_with_session, session_factory, fail, claimed, FAILED_RESTART, "crashed", retry=True)
    except PoolStopped:
        return False  # shutting down: the job stays running, and recover_interrupted takes it at the next start
    except Exception:
        log.exception("A download couldn't be built")
        await asyncio.to_thread(_with_session, session_factory, fail, claimed, FAILED_ERROR, "error")
    else:
        if await asyncio.to_thread(_with_session, session_factory, finish, claimed, outcome):
            await _notify(session_factory, claimed.export_id)
    return True


async def work(session_factory: sessionmaker, pool: RenderPool) -> None:
    """For ever: the next job, or a short rest when there is none. A failed round is logged and never ends the loop."""
    while True:
        try:
            busy = await run_next(session_factory, pool)
        except Exception:
            log.exception("A download round failed")
            busy = False
        if not busy:
            await asyncio.sleep(IDLE_SECONDS)


# --- after a restart
def _sweep_part_files() -> None:
    """Part files a killed build left. Run before the worker starts, so no build is writing one. A folder it can't
    read is logged and ends the sweep: it never stops Keevah starting."""
    root = identity.data_home() / exports.FOLDER
    try:
        if root.is_symlink() or not root.is_dir():
            return
        for folder in root.iterdir():
            if folder.is_dir() and not folder.is_symlink():
                exports.unlink_files(list(folder.glob("*.part")))
    except OSError as exc:
        log.warning("Couldn't sweep the unfinished download files in %s (%s)", exports.FOLDER,
                    exc.strerror or type(exc).__name__)


def recover_interrupted(session_factory: sessionmaker) -> int:
    """Jobs left running by a restart: waiting again while they have an attempt left, otherwise failed. Returns how
    many were found."""
    with session_factory() as db:
        rows = list(db.scalars(select(ReportExport).where(ReportExport.status == exports.RUNNING)))
        for row in rows:
            if row.attempts < MAX_ATTEMPTS:
                files = exports.files_of(row)
                row.status, row.file_name, row.started_at = exports.PENDING, None, None
                db.commit()
                exports.unlink_files(files)
            else:
                _fail_row(db, row, FAILED_RESTART, "interrupted")
    _sweep_part_files()
    return len(rows)


# --- the hourly sweep: nothing outlives a day (S7)
KEEP_ROWS = timedelta(days=7)  # a row is forgotten this long after it was asked for
ORPHAN_AGE = timedelta(hours=1)  # a file no row names is deleted once it is this old (never one being written)


def _expire_lapsed(session_factory: sessionmaker, now: datetime) -> None:
    """Ready files past their 24 hours, one organisation at a time: marked expired and committed, then deleted. Jobs
    still waiting or running past KEEP_ROWS fail; then rows past KEEP_ROWS are forgotten."""
    with session_factory() as db:
        tenant_ids = list(db.scalars(select(ReportExport.tenant_id).where(ReportExport.status == exports.READY)
                                     .distinct()))
        for tenant_id in tenant_ids:
            paths = exports.expire_ready(db, tenant_id, reason="time", now=now)
            db.commit()
            exports.unlink_files(paths)
        # A job still waiting or running this long after it was asked for came back with a restored backup: it
        # fails (and is forgotten just below), so it never builds or emails anyone
        for row in list(db.scalars(select(ReportExport).where(ReportExport.status.in_(exports.ACTIVE),
                                                              ReportExport.created_at < now - KEEP_ROWS))):
            _fail_row(db, row, FAILED_RESTART, "interrupted")
        db.execute(delete(ReportExport).where(ReportExport.status.not_in(exports.ACTIVE),
                                              ReportExport.created_at < now - KEEP_ROWS))
        db.commit()


def _kept_files(session_factory: sessionmaker) -> tuple[set[int], set[tuple[int, str]]]:
    """The organisations there are, and the files a ready or running row names (a running row owns its part file)."""
    with session_factory() as db:
        tenant_ids = set(db.scalars(select(Tenant.id)))
        named = set()
        for tenant_id, name in db.execute(select(ReportExport.tenant_id, ReportExport.file_name).where(
                ReportExport.status.in_((exports.READY, exports.RUNNING)), ReportExport.file_name.is_not(None))):
            named |= {(tenant_id, name), (tenant_id, name + ".part")}
    return tenant_ids, named


def _older_file(path: Path, cutoff: float) -> bool:
    """A plain file last written before `cutoff`; one that vanished meanwhile is not (the rest of the folder goes on)."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return not stat.S_ISDIR(info.st_mode) and info.st_mtime < cutoff


def _sweep_orphans(tenant_ids: set[int], named: set[tuple[int, str]], now: datetime) -> None:
    """Files no row names, once older than ORPHAN_AGE, and the folders of organisations that are gone. A file that
    can't be deleted yet (on Windows, one still being downloaded) stays, and goes on a later run."""
    cutoff = (now - ORPHAN_AGE).replace(tzinfo=UTC).timestamp()
    root = identity.data_home() / exports.FOLDER
    try:
        if root.is_symlink() or not root.is_dir():
            return
        folders = list(root.iterdir())
    except OSError as exc:
        log.warning("Couldn't sweep %s (%s)", exports.FOLDER, exc.strerror or type(exc).__name__)
        return
    for folder in folders:
        if not folder.name.isdigit():
            continue  # not an organisation's: left alone
        tenant_id = int(folder.name)
        try:
            if folder.is_symlink():
                folder.unlink()
            elif tenant_id not in tenant_ids:
                shutil.rmtree(folder)
            elif folder.is_dir():
                exports.unlink_files([f for f in folder.iterdir() if (tenant_id, f.name) not in named
                                      and _older_file(f, cutoff)])
        except OSError as exc:
            log.warning("Couldn't sweep the download files of organisation %s (%s)", tenant_id,
                        exc.strerror or type(exc).__name__)


def sweep(session_factory: sessionmaker, now: datetime | None = None) -> None:
    """Hourly: expire ready files past their 24 hours, forget rows older than KEEP_ROWS that aren't waiting or being
    built, delete files no row names and the folders of organisations that are gone. Never raises on a file."""
    now = now or utcnow()
    _expire_lapsed(session_factory, now)
    tenant_ids, named = _kept_files(session_factory)
    _sweep_orphans(tenant_ids, named, now)


def jobs(session_factory: sessionmaker) -> list[Job]:
    return [Job("report-exports-sweep", partial(sweep, session_factory), every=timedelta(hours=1))]
