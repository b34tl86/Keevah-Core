"""One backup run, its status on the System page, and the jobs that run and watch backups.

Jobs (the scheduler runs them in the one process that holds its lock):
- `backup_nightly`, daily at BACKUP_TIME (server time): a backup.
- `backup_watch`, every hour, and so also once at start. At start it makes a backup when the last good one is more
  than 26 hours old (or there has never been one): a server that was off at night, or whose nightly run crashed,
  catches up. Every other hour it only reports the state of backups to the outage alerts.

How results reach the outage alerts (`alerts.report`, key "backup"): every run reports its own result, and the
hourly check reports the state the last run left: "Backup failed" while the last run failed, "No backup in 26
hours" when the last success is older than that, and, in production only, "Backups aren't set up" while BACKUP_DIR
or BACKUP_AGE_RECIPIENT is missing. The alert engine opens an incident after two failed results in a row and closes
it after two good ones, so a failed night becomes an incident at the next hourly check (within the hour), and a good
run closes it at the hourly check after it. In development "not set up" is shown on the System page only.

Leftovers: a run killed half way (a crash, a power cut) can leave its plain copies in a staging folder beside the
database (`.keevah-backup-*`, mode 700) and a half-written `<archive>.part` in BACKUP_DIR. Every run, and the watch's
first run at start-up, removes those not changed for an hour (only these names; links are never followed).

Everything here blocks (files, SQLite, SMTP through the alerts): call it from a thread in async code.
"""
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.models import SystemSetting, User
from backend.services import alerts, audit_service
from backend.services.alerts import Observation
from backend.services.backup import BackupError, archive
from backend.services.backup.targets import BackupTarget, FolderTarget, archive_name
from backend.services.scheduler import Job

log = logging.getLogger(__name__)

STATUS_KEY = "backup_status"
ALERT_KEY = "backup"
STALE_AFTER = timedelta(hours=26)
WATCH_EVERY = timedelta(hours=1)
NIGHTLY_JOB, WATCH_JOB = "backup_nightly", "backup_watch"
FAILED, STALE, NOT_SET_UP = "Backup failed", "No backup in 26 hours", "Backups aren't set up"
NOT_SET_UP_DETAIL = "Set BACKUP_DIR and BACKUP_AGE_RECIPIENT in .env, then restart Keevah."
STAGING_PREFIX = ".keevah-backup-"
# What tempfile.TemporaryDirectory(prefix=STAGING_PREFIX) names a run's staging folder: nothing else is ours.
STAGING_NAME = re.compile(re.escape(STAGING_PREFIX) + r"[a-z0-9_]{8}")
LEFTOVER_AFTER = timedelta(hours=1)

_running = threading.Lock()  # one backup at a time in this process (nightly, start-up or "Back up now")


@dataclass(frozen=True)
class BackupResult:
    ok: bool
    at: datetime  # when the run started (naive UTC); the archive is named after it
    size_bytes: int | None
    name: str | None
    detail: str


def configured() -> bool:
    return bool(settings.backup_dir.strip() and settings.backup_age_recipient.strip())


def folder_target() -> FolderTarget:
    return FolderTarget(Path(settings.backup_dir.strip()))


def is_running() -> bool:
    return _running.locked()


def read_status(db: Session) -> dict | None:
    row = db.get(SystemSetting, STATUS_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else None


def _parse(value) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _when(at: datetime) -> str:
    return f"{at.day} {at:%b %H:%M} UTC"


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


# ------------------------------------------------------------------ leftovers of a run that stopped half way


def _last_change(folder: Path) -> float:
    """When anything in `folder` last changed (a run still going keeps writing). Links aren't followed."""
    newest = folder.lstat().st_mtime
    for top, dirs, files in os.walk(folder):
        for name in (*dirs, *files):
            try:
                newest = max(newest, os.lstat(os.path.join(top, name)).st_mtime)
            except OSError:
                pass
    return newest


def remove_leftovers(staging_parent: Path | None, target: BackupTarget | None, now: float | None = None) -> None:
    """Remove the plain copies a run killed half way left beside the database, and its half-written archive in the
    backup folder, once nothing in them has changed for an hour. Never raises: a leftover is no reason for a backup
    to fail."""
    before = (time.time() if now is None else now) - LEFTOVER_AFTER.total_seconds()
    if staging_parent is not None:
        try:
            entries = list(os.scandir(staging_parent))
        except OSError:
            entries = []
        for entry in entries:
            try:
                if (STAGING_NAME.fullmatch(entry.name) and entry.is_dir(follow_symlinks=False)
                        and _last_change(Path(entry.path)) < before):
                    shutil.rmtree(entry.path)  # removes links inside, never what they point to
                    log.warning("Backups: removed %s, plain copies left by a run that stopped half way", entry.name)
            except OSError as exc:
                log.warning("Backups: couldn't remove %s (%s)", entry.name, exc.strerror or type(exc).__name__)
    if (remove_parts := getattr(target, "remove_stale_parts", None)) is not None:
        remove_parts(before)


def _leftovers_at_start(sources: archive.Sources | None, target_factory: Callable[[], BackupTarget]) -> None:
    try:
        staging_parent = (sources or archive.Sources.from_settings()).database.parent
    except BackupError:  # no local SQLite file: no run ever staged anything
        staging_parent = None
    remove_leftovers(staging_parent, target_factory() if configured() else None)


# ------------------------------------------------------------------ one run

SPACE_MARGIN = 64 * 1024 * 1024  # and at least a tenth of the data on top, for the archive's own overhead


def _data_size(sources: archive.Sources) -> int:
    """About what a backup copies: the database (and its write-ahead log), the .env and the files."""
    total = 0
    paths = [sources.database, sources.database.with_name(sources.database.name + "-wal")]
    if sources.env_file is not None:
        paths.append(sources.env_file)
    for folder in (sources.knowledge, sources.failed_ingest):
        paths.extend(archive._files_under(folder))
    for path in paths:
        try:
            total += path.stat().st_size
        except OSError:
            pass
    return total


_unmeasured_logged: set[str] = set()


def _free_space(path: Path) -> int | None:
    """Free bytes on `path`'s disk; None (logged once) when the disk doesn't report a size, as some network and
    FUSE mounts don't: that's "can't tell", never "full"."""
    usage = shutil.disk_usage(path)
    if usage.total:
        return usage.free
    if str(path) not in _unmeasured_logged:
        _unmeasured_logged.add(str(path))
        log.warning("Backup: %s doesn't report its size, so its free space isn't checked", path)
    return None


def _check_room(sources: archive.Sources, target: BackupTarget) -> None:
    """Fail before anything is written when the staging area or the backup folder can't hold the run. Staging
    holds the plain copies and the archive at once (about twice the data); the folder gets one sealed archive (up
    to the data's size, when it doesn't compress). On one disk the larger need counts: the plain copies are gone
    before the folder gets its copy. A disk that reports no size isn't checked."""
    data = _data_size(sources)
    margin = max(SPACE_MARGIN, data // 10)
    staging_need, target_need = 2 * data + margin, data + margin
    free_bytes = getattr(target, "free_bytes", None)
    staging_dir = sources.database.parent
    folder = getattr(target, "root", None)
    try:
        staging_free = _free_space(staging_dir)
        target_free = free_bytes() if free_bytes is not None else None
        same_disk = folder is not None and staging_dir.stat().st_dev == os.stat(folder).st_dev
    except OSError:
        return  # can't tell: let the run itself say what's wrong
    if folder is not None and free_bytes is not None and target_free is None and str(folder) not in _unmeasured_logged:
        _unmeasured_logged.add(str(folder))
        log.warning("Backup: %s doesn't report its size, so its free space isn't checked", folder)
    if same_disk:
        staging_need = target_need = max(staging_need, target_need)
    for free, need, where in ((staging_free, staging_need, f"beside the database ({staging_dir})"),
                              (target_free, target_need, f"in the backup folder ({folder})")):
        if free is not None and free < need:
            raise BackupError(f"There isn't enough free space {where} for a backup: {_size(free)} free, about "
                              f"{_size(need)} needed. Free some space, then back up again.")


def _attempt(target: BackupTarget, now: datetime, sources: archive.Sources | None, recipient: str,
             keep: int) -> BackupResult:
    name = archive_name(now)
    try:
        archive.recipient(recipient)  # a bad key fails before the database is copied
        sources = sources or archive.Sources.from_settings()
        remove_leftovers(sources.database.parent, target)
        if not sources.database.is_file():
            raise BackupError(f"The database file {sources.database} doesn't exist.")
        _check_room(sources, target)
        # Staged beside the database: room for its copy where the database itself fits, and never on the NAS.
        with tempfile.TemporaryDirectory(prefix=STAGING_PREFIX, dir=sources.database.parent) as tmp:
            plain = archive.build(Path(tmp), sources=sources)
            sealed = archive.encrypt(plain, recipient)
            plain.unlink()
            size = sealed.stat().st_size
            target.put(name, sealed)
    except BackupError as exc:
        return BackupResult(False, now, None, None, str(exc))
    except Exception as exc:  # any other failure is a failed backup too, with its trace in the log
        log.exception("Backup: unexpected failure")
        return BackupResult(False, now, None, None, f"Unexpected error ({type(exc).__name__}); see the server log.")

    detail = f"Saved {_size(size)} as {name}."
    try:
        others = [n for n in target.list() if n != name]  # never the archive just written, whatever the clock did
        for old in others[:max(0, len(others) + 1 - keep)]:
            target.delete(old)
    except (OSError, BackupError, ValueError) as exc:
        log.warning("Backup: couldn't remove older archives: %s", exc)
        detail += " Older copies couldn't be removed; see the server log."
    if sources.env_file is None or not sources.env_file.is_file():
        detail += " No .env was found to include."
    elif not archive.env_holds_key(sources.env_file, settings.db_encrypt_key):
        detail += " The .env doesn't hold the database key in use: keep DB_ENCRYPT_KEY safe separately."
    return BackupResult(True, now, size, name, detail)


def _record(session_factory: Callable[[], Session], result: BackupResult, trigger: str,
            requested_by: int | None) -> None:
    try:
        with session_factory() as db:
            previous = read_status(db) or {}
            value = {"at": result.at.isoformat(), "ok": result.ok, "size_bytes": result.size_bytes,
                     "name": result.name, "detail": result.detail,
                     "last_success_at": result.at.isoformat() if result.ok else previous.get("last_success_at")}
            row = db.get(SystemSetting, STATUS_KEY)
            if row is None:
                db.add(SystemSetting(key=STATUS_KEY, value=value))
            else:
                row.value = value
            if not result.ok:
                actor = db.get(User, requested_by) if requested_by is not None else None
                audit_service.record(db, "backup.failed", actor=actor, tenant_id=None, outcome="failure",
                                     details={"detail": result.detail, "trigger": trigger})
            db.commit()
    except SQLAlchemyError:
        log.exception("Backup: couldn't save the result of this run (%s)", "ok" if result.ok else "failed")


def _observation(result: BackupResult) -> Observation:
    return Observation(ALERT_KEY, None, result.ok, FAILED, result.detail)


def run_backup(session_factory: Callable[[], Session], target: BackupTarget, now: datetime, *,
               sources: archive.Sources | None = None, recipient: str | None = None, keep: int | None = None,
               trigger: str = "nightly", requested_by: int | None = None) -> BackupResult | None:
    """Back up now (`now` is naive UTC): build, encrypt to BACKUP_AGE_RECIPIENT, put it in the target, keep the
    newest BACKUP_KEEP archives, then store the result as the System page's status, audit a failure
    (`backup.failed`) and report it to the outage alerts. Returns None, doing nothing, when another backup is
    already running in this process."""
    if not _running.acquire(blocking=False):
        log.info("Backup: one is already running; skipping this %s run", trigger)
        return None
    try:
        result = _attempt(target, now, sources, recipient or settings.backup_age_recipient,
                          keep or settings.backup_keep)
        if result.ok:
            log.info("Backup (%s): %s", trigger, result.detail)
        else:
            log.error("Backup (%s) failed: %s", trigger, result.detail)
        _record(session_factory, result, trigger, requested_by)
    finally:
        _running.release()
    alerts.report(_observation(result))  # may email (slowly): outside the lock, so it never holds up the next run
    return result


def requested_backup(user_id: int) -> None:
    """"Back up now" on the System page (a background task after the request is answered)."""
    from backend.database import SessionLocal

    run_backup(SessionLocal, folder_target(), utcnow(), trigger="requested", requested_by=user_id)


# ------------------------------------------------------------------ watching


def _stale(status: dict | None, now: datetime) -> bool:
    last = _parse((status or {}).get("last_success_at"))
    return last is None or now - last > STALE_AFTER


def health(status: dict | None, now: datetime) -> Observation | None:
    """What the last run left, for the outage alerts. None: nothing to watch (not set up, in development)."""
    if not configured():
        if not settings.is_production:
            return None
        return Observation(ALERT_KEY, None, False, NOT_SET_UP, NOT_SET_UP_DETAIL)
    status = status or {}
    if status.get("ok") is False:
        return Observation(ALERT_KEY, None, False, FAILED, status.get("detail") or "")
    last = _parse(status.get("last_success_at"))
    if _stale(status, now):
        detail = f"The last good backup was at {_when(last)}." if last else "No backup has succeeded yet."
        return Observation(ALERT_KEY, None, False, STALE, detail)
    return Observation(ALERT_KEY, None, True, FAILED, f"The last good backup was at {_when(last)}.")


def check_health(session_factory: Callable[[], Session], now: datetime) -> None:
    """The hourly check: report the state of backups to the outage alerts."""
    with session_factory() as db:
        status = read_status(db)
    observation = health(status, now)
    if observation is not None:
        alerts.report(observation)
    elif (engine := alerts.current()) is not None:  # not watched (development): nothing stays open for it
        engine.forget(ALERT_KEY, None, "backups aren't set up")


def next_run_at() -> datetime | None:
    """The next nightly run, as naive UTC (None when backups aren't set up)."""
    if not configured():
        return None
    from backend.services.scheduler import scheduler

    planned = next((s.next_run_at for s in scheduler.status() if s.name == NIGHTLY_JOB and s.next_run_at), None)
    if planned is None:  # this process doesn't run the timed jobs: the next BACKUP_TIME, server time
        local = datetime.now()
        planned = datetime.combine(local.date(), settings.backup_time)
        if planned <= local:
            planned += timedelta(days=1)
    return planned.astimezone(UTC).replace(tzinfo=None)  # naive here means server local time


def jobs(session_factory: Callable[[], Session], *, sources: archive.Sources | None = None,
         target_factory: Callable[[], BackupTarget] = folder_target,
         now: Callable[[], datetime] = utcnow) -> list[Job]:
    started = threading.Event()  # set by the watch's first run, the one at start-up

    def nightly() -> None:
        if configured():  # not set up: the hourly check says so
            run_backup(session_factory, target_factory(), now(), sources=sources, trigger="nightly")

    def watch() -> None:
        at_start = not started.is_set()
        started.set()
        if at_start:
            _leftovers_at_start(sources, target_factory)
        if at_start and configured():
            with session_factory() as db:
                status = read_status(db)
            if _stale(status, now()):
                run_backup(session_factory, target_factory(), now(), sources=sources, trigger="start-up")
                return  # it reported its own result
        check_health(session_factory, now())

    return [Job(NIGHTLY_JOB, nightly, daily_at=settings.backup_time),
            Job(WATCH_JOB, watch, every=WATCH_EVERY)]
