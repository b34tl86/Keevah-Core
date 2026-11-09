"""One backup run, its status and history, who's told, and the jobs that run and watch backups.

Where backups go, the key they're sealed to, when they run, how many are kept and who's emailed come from
Settings → Backups (`options`), or from .env until a super admin saves them there.

Jobs (the scheduler runs them in the one process that holds its lock):
- `backup_nightly`, at the saved schedule (daily, weekly or monthly, at a time in a time zone): a backup. Saving the
  schedule moves the next run at once (`apply_schedule`).
- `backup_watch`, every hour, and so also once at start. At start it makes a backup when the last good one is more
  than 26 hours old (or there has never been one) and the schedule is daily: a server that was off at night, or
  whose nightly run crashed, catches up. Every other hour it reports the state of backups to the outage alerts,
  and checks the location can still be reached and has room.

How results reach the outage alerts (`alerts.report`, key "backup"): every run reports its own result, and the
hourly check reports the state the last run left: "Backup failed", "Backup location unreachable", "Backup location
is full", "No backup in 26 hours" (daily schedules only; weekly and monthly ones get their own allowance), and, in
production only, "Backups aren't set up". The alert engine opens an incident after two failed results in a row and
closes it after two good ones.

Who's emailed: after each run, the addresses in Settings → Backups (every super admin when none are set), on
failure only or on every run.

Leftovers: a run killed half way (a crash, a power cut) can leave its plain copies in a staging folder beside the
database (`.keevah-backup-*`, mode 700) and a half-written `<archive>.part` in a backup folder. Every run, and the
watch's first run at start-up, removes those not changed for an hour (only these names; links are never followed).

Everything here blocks (files, SQLite, SMTP, the network): call it from a thread in async code.
"""
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.models import SystemSetting, User
from backend.services import alerts, audit_service
from backend.services.alerts import Observation
from backend.services.backup import BackupError, archive, options
from backend.services.backup.targets import (
    BackupTarget,
    LocationFull,
    LocationUnreachable,
    archive_name,
    archive_time,
    describe,
)
from backend.services.scheduler import Job

log = logging.getLogger(__name__)

STATUS_KEY = "backup_status"
HISTORY_KEY = "backup_history"
COPY_KEY = "backup_copy"
HISTORY_LENGTH = 30
ALERT_KEY = "backup"
STALE_AFTER = timedelta(hours=26)
STALE_AFTER_BY_SCHEDULE = {"day": STALE_AFTER, "week": timedelta(days=8), "month": timedelta(days=32)}
WATCH_EVERY = timedelta(hours=1)
NIGHTLY_JOB, WATCH_JOB = "backup_nightly", "backup_watch"
FAILED, STALE, NOT_SET_UP = "Backup failed", "No backup in 26 hours", "Backups aren't set up"
UNREACHABLE, FULL = "Backup location unreachable", "Backup location is full"
NOT_SET_UP_DETAIL = "Choose where backups go and the key they're encrypted to in Settings → Backups."
STAGING_PREFIX = ".keevah-backup-"
# What tempfile.TemporaryDirectory(prefix=STAGING_PREFIX) names a run's staging folder: nothing else is ours.
STAGING_NAME = re.compile(re.escape(STAGING_PREFIX) + r"[a-z0-9_]{8}")
LEFTOVER_AFTER = timedelta(hours=1)

_running = threading.Lock()  # one backup at a time in this process (nightly, start-up or "Back up now")
_copying = threading.Lock()


@dataclass(frozen=True)
class BackupResult:
    ok: bool
    at: datetime  # when the run started (naive UTC); the archive is named after it
    size_bytes: int | None
    name: str | None
    detail: str
    problem: str | None = None  # "unreachable" or "full": the location's fault
    where: str = field(default="")


def configured(db: Session | None) -> bool:
    return options.configured(db)


def current_target(db: Session | None) -> BackupTarget | None:
    """Where backups go now (Settings → Backups, else BACKUP_DIR), or None when that isn't set."""
    return options.current_target(db)


def is_running() -> bool:
    return _running.locked()


def is_copying() -> bool:
    return _copying.locked()


def _read(db: Session, key: str):
    row = db.get(SystemSetting, key)
    return row.value if row else None


def _write(db: Session, key: str, value) -> None:
    row = db.get(SystemSetting, key)
    if row is None:
        db.add(SystemSetting(key=key, value=value))
    else:
        row.value = value


def read_status(db: Session) -> dict | None:
    value = _read(db, STATUS_KEY)
    return dict(value) if isinstance(value, dict) else None


def read_history(db: Session) -> list[dict]:
    value = _read(db, HISTORY_KEY)
    runs = value.get("runs") if isinstance(value, dict) else None
    return [r for r in runs if isinstance(r, dict)] if isinstance(runs, list) else []


def read_copy(db: Session) -> dict | None:
    value = _read(db, COPY_KEY)
    return dict(value) if isinstance(value, dict) else None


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


def _leftovers_at_start(sources: archive.Sources | None, target: BackupTarget | None) -> None:
    try:
        staging_parent = (sources or archive.Sources.from_settings()).database.parent
    except BackupError:  # no local SQLite file: no run ever staged anything
        staging_parent = None
    remove_leftovers(staging_parent, target)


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
    """Fail before anything is written when the staging area or the backup location can't hold the run. Staging
    holds the plain copies and the archive at once (about twice the data); the location gets one sealed archive (up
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
    where_target = f"in {describe(target)}" if folder is None else f"in the backup folder ({folder})"
    for free, need, where, error in ((staging_free, staging_need, f"beside the database ({staging_dir})", BackupError),
                                     (target_free, target_need, where_target, LocationFull)):
        if free is not None and free < need:
            raise error(f"There isn't enough free space {where} for a backup: {_size(free)} free, about "
                        f"{_size(need)} needed. Free some space, then back up again.")


def _prune(target: BackupTarget, name: str, keep: dict, now: datetime) -> None:
    """Remove older archives by the retention rule; never the archive just written, whatever the clock did."""
    others = [n for n in target.list() if n != name]
    if keep.get("by") == "days":
        cutoff = now - timedelta(days=int(keep.get("days", 30)))
        old = [n for n in others if (archive_time(n) or now) < cutoff]
    else:
        count = int(keep.get("count", 14))
        old = others[:max(0, len(others) + 1 - count)]
    for archive_file in old:
        target.delete(archive_file)


def _attempt(target: BackupTarget, now: datetime, sources: archive.Sources | None, recipient: str,
             keep: dict) -> BackupResult:
    name = archive_name(now)
    where = describe(target)
    try:
        archive.recipient(recipient)  # a bad key fails before the database is copied
        sources = sources or archive.Sources.from_settings()
        remove_leftovers(sources.database.parent, target)
        if not sources.database.is_file():
            raise BackupError(f"The database file {sources.database} doesn't exist.")
        _check_room(sources, target)
        # Staged beside the database: room for its copy where the database itself fits, and never on the NAS.
        with tempfile.TemporaryDirectory(prefix=STAGING_PREFIX, dir=sources.database.parent) as tmp:
            plain = archive.build(Path(tmp), sources=sources, recipient_text=recipient)
            sealed = archive.encrypt(plain, recipient)
            plain.unlink()
            size = sealed.stat().st_size
            target.put(name, sealed)
    except LocationUnreachable as exc:
        return BackupResult(False, now, None, None, str(exc), "unreachable", where)
    except LocationFull as exc:
        return BackupResult(False, now, None, None, str(exc), "full", where)
    except BackupError as exc:
        return BackupResult(False, now, None, None, str(exc), None, where)
    except Exception as exc:  # any other failure is a failed backup too, with its trace in the log
        log.exception("Backup: unexpected failure")
        return BackupResult(False, now, None, None, f"Unexpected error ({type(exc).__name__}); see the server log.",
                            None, where)

    detail = f"Saved {_size(size)} as {name}."
    try:
        _prune(target, name, keep, now)
    except (OSError, BackupError, ValueError) as exc:
        log.warning("Backup: couldn't remove older archives: %s", exc)
        detail += " Older copies couldn't be removed; see the server log."
    if sources.env_file is None or not sources.env_file.is_file():
        detail += " No .env was found to include."
    elif not archive.env_holds_key(sources.env_file, settings.db_encrypt_key):
        detail += " The .env doesn't hold the database key in use: keep DB_ENCRYPT_KEY safe separately."
    return BackupResult(True, now, size, name, detail, None, where)


def _record(session_factory: Callable[[], Session], result: BackupResult, trigger: str,
            requested_by: int | None) -> None:
    try:
        with session_factory() as db:
            previous = read_status(db) or {}
            value = {"at": result.at.isoformat(), "ok": result.ok, "size_bytes": result.size_bytes,
                     "name": result.name, "detail": result.detail, "problem": result.problem,
                     "last_success_at": result.at.isoformat() if result.ok else previous.get("last_success_at")}
            _write(db, STATUS_KEY, value)
            runs = [{"at": value["at"], "ok": result.ok, "size_bytes": result.size_bytes, "name": result.name,
                     "detail": result.detail, "trigger": trigger, "where": result.where}, *read_history(db)]
            _write(db, HISTORY_KEY, {"runs": runs[:HISTORY_LENGTH]})
            if not result.ok:
                actor = db.get(User, requested_by) if requested_by is not None else None
                audit_service.record(db, "backup.failed", actor=actor, tenant_id=None, outcome="failure",
                                     details={"detail": result.detail, "trigger": trigger})
            db.commit()
    except SQLAlchemyError:
        log.exception("Backup: couldn't save the result of this run (%s)", "ok" if result.ok else "failed")


def _observation(result: BackupResult) -> Observation:
    title = {"unreachable": UNREACHABLE, "full": FULL}.get(result.problem or "", FAILED)
    return Observation(ALERT_KEY, None, result.ok, title, result.detail)


def _notify(session_factory: Callable[[], Session], result: BackupResult, trigger: str, notify: dict) -> None:
    """Email how the run went to the chosen addresses (every super admin when none are chosen). Never raises."""
    if result.ok and notify.get("failures_only", True):
        return
    from backend.services.notifications import Notice, Recipient, channels, notify_operators
    from backend.services.public_links import public_url

    if result.ok:
        notice = Notice(subject="Keevah backup finished", severity="info",
                        lines=[f"The {trigger} backup at {_when(result.at)} finished.", result.detail],
                        link=public_url("/system#backups"))
    else:
        notice = Notice(subject="Keevah backup failed", severity="critical",
                        lines=[f"The {trigger} backup at {_when(result.at)} failed.", result.detail,
                               "Check Settings → Backups, then back up again from System health."],
                        link=public_url("/settings/backups"))
    try:
        with session_factory() as db:
            to = [str(a) for a in notify.get("to") or []]
            if not to:
                notify_operators(db, notice)
                return
            active = [c for c in channels() if c.configured(db)]
            if not active:
                log.warning("Backup: no email server is set up, so nobody was told how the backup went")
                return
            for address in to:
                for channel in active:
                    ok, detail = channel.send(db, Recipient(name=address, email=address), notice)
                    if not ok:
                        log.warning("Backup: couldn't email the result to %s: %s", address, detail)
    except Exception:
        log.exception("Backup: couldn't send the result by email")


def run_backup(session_factory: Callable[[], Session], target: BackupTarget | None, now: datetime, *,
               sources: archive.Sources | None = None, recipient: str | None = None, keep: int | dict | None = None,
               trigger: str = "nightly", requested_by: int | None = None) -> BackupResult | None:
    """Back up now (`now` is naive UTC): build, encrypt to the age key, put it in the target (None: the one in
    Settings → Backups), apply the retention rule, then store the result and its history, audit a failure
    (`backup.failed`), report it to the outage alerts and email it. Returns None, doing nothing, when another
    backup is already running in this process."""
    if not _running.acquire(blocking=False):
        log.info("Backup: one is already running; skipping this %s run", trigger)
        return None
    try:
        with session_factory() as db:
            saved = options.raw(db)
        rule = {"by": "count", "count": keep} if isinstance(keep, int) else (keep or saved.get("keep") or {})
        result = None
        if target is None:
            try:
                target = options.current_target_from(saved)
            except LocationUnreachable as exc:
                result = BackupResult(False, now, None, None, str(exc), "unreachable")
        if result is None:
            result = (_attempt(target, now, sources, recipient or saved.get("age_recipient") or "", rule)
                      if target is not None else
                      BackupResult(False, now, None, None, f"{NOT_SET_UP}. {NOT_SET_UP_DETAIL}"))
        if result.ok:
            log.info("Backup (%s): %s", trigger, result.detail)
        else:
            log.error("Backup (%s) failed: %s", trigger, result.detail)
        _record(session_factory, result, trigger, requested_by)
    finally:
        _running.release()
    alerts.report(_observation(result))  # may email (slowly): outside the lock, so it never holds up the next run
    _notify(session_factory, result, trigger, saved.get("notify") or {})
    return result


def requested_backup(user_id: int) -> None:
    """"Back up now" (a background task after the request is answered)."""
    from backend.database import SessionLocal

    run_backup(SessionLocal, None, utcnow(), trigger="requested", requested_by=user_id)


# ------------------------------------------------------------------ the list, and copying to a new location


def list_backups(db: Session) -> dict:
    """The archives in the current location, newest first, with each one's time, size and the run that made it;
    and runs that failed (no archive). `error` when the location can't be listed."""
    history = read_history(db)
    by_name = {r.get("name"): r for r in history if r.get("name")}
    items, error, where = [], None, None
    try:
        target = current_target(db)
        if target is not None:
            where = describe(target)
            entries = target.entries() if hasattr(target, "entries") else []
            for entry in entries:
                run = by_name.get(entry.name, {})
                made = archive_time(entry.name)
                items.append({"name": entry.name, "at": made.isoformat() if made else None,
                              "size_bytes": entry.size, "ok": True, "trigger": run.get("trigger")})
    except (BackupError, OSError) as exc:
        error = str(exc) if isinstance(exc, BackupError) else (exc.strerror or type(exc).__name__)
    failures = [{"name": None, "at": r.get("at"), "size_bytes": None, "ok": False, "trigger": r.get("trigger"),
                 "detail": r.get("detail")} for r in history if r.get("ok") is False]
    rows = sorted(items + failures, key=lambda r: r.get("at") or "", reverse=True)
    return {"location": where, "items": rows, "error": error}


def _set_copy(session_factory: Callable[[], Session], **value) -> None:
    try:
        with session_factory() as db:
            _write(db, COPY_KEY, value)
            db.commit()
    except SQLAlchemyError:
        log.exception("Backup: couldn't save the copy's progress")


def copy_previous(session_factory: Callable[[], Session], user_id: int | None) -> None:
    """Copy the archives in the previous location that the current one hasn't got (never deleting any). A
    background task: its progress is SystemSetting "backup_copy"."""
    if not _copying.acquire(blocking=False):
        return
    try:
        with session_factory() as db:
            saved = options.raw(db)
        source_location, started = saved.get("previous_location"), utcnow().isoformat()
        if not source_location or not saved.get("location"):
            _set_copy(session_factory, state="failed", detail="There's no earlier location to copy from.",
                      at=started, copied=0, total=0)
            return
        try:
            source, dest = options.target_for(source_location), options.target_for(saved["location"])
            have = set(dest.list())
            todo = [n for n in source.list() if n not in have]
        except (BackupError, OSError) as exc:
            _set_copy(session_factory, state="failed", detail=str(exc), at=started, copied=0, total=0)
            return
        _set_copy(session_factory, state="copying", detail=None, at=started, copied=0, total=len(todo))
        copied = 0
        try:
            for name in todo:
                with tempfile.TemporaryDirectory(prefix=".keevah-copy-") as tmp:
                    path = Path(tmp) / name
                    source.get(name, path)
                    dest.put(name, path)
                copied += 1
                _set_copy(session_factory, state="copying", detail=None, at=started, copied=copied, total=len(todo))
        except (BackupError, OSError) as exc:
            detail = str(exc) if isinstance(exc, BackupError) else (exc.strerror or type(exc).__name__)
            _set_copy(session_factory, state="failed", detail=f"Copied {copied} of {len(todo)}: {detail}",
                      at=started, copied=copied, total=len(todo))
            return
        _set_copy(session_factory, state="done", detail=None, at=started, copied=copied, total=len(todo))
        log.info("Backup: copied %d archive(s) from %s to %s", copied, describe(source), describe(dest))
    finally:
        _copying.release()


# ------------------------------------------------------------------ watching


def _stale_after(schedule: dict | None) -> timedelta:
    return STALE_AFTER_BY_SCHEDULE.get((schedule or {}).get("every", "day"), STALE_AFTER)


def _stale(status: dict | None, now: datetime, schedule: dict | None = None) -> bool:
    last = _parse((status or {}).get("last_success_at"))
    return last is None or now - last > _stale_after(schedule)


def health(status: dict | None, now: datetime, is_configured: bool, schedule: dict | None = None
           ) -> Observation | None:
    """What the last run left, for the outage alerts. None: nothing to watch (not set up, in development)."""
    if not is_configured:
        if not settings.is_production:
            return None
        return Observation(ALERT_KEY, None, False, NOT_SET_UP, NOT_SET_UP_DETAIL)
    status = status or {}
    if status.get("ok") is False:
        title = {"unreachable": UNREACHABLE, "full": FULL}.get(status.get("problem") or "", FAILED)
        return Observation(ALERT_KEY, None, False, title, status.get("detail") or "")
    last = _parse(status.get("last_success_at"))
    if _stale(status, now, schedule):
        detail = f"The last good backup was at {_when(last)}." if last else "No backup has succeeded yet."
        allowance = _stale_after(schedule)
        title = STALE if allowance == STALE_AFTER else f"No backup in {allowance.days} days"
        return Observation(ALERT_KEY, None, False, title, detail)
    return Observation(ALERT_KEY, None, True, FAILED, f"The last good backup was at {_when(last)}.")


def _location_problem(target: BackupTarget, status: dict) -> Observation | None:
    """Between runs: the location can't be reached, or hasn't room for another backup like the last."""
    try:
        target.list()
        free = target.free_bytes() if hasattr(target, "free_bytes") else None
    except LocationUnreachable as exc:
        return Observation(ALERT_KEY, None, False, UNREACHABLE, str(exc))
    except (BackupError, OSError):
        return None  # the next run says what's wrong
    last_size = status.get("size_bytes") or 0
    if free is not None and last_size and free < last_size + SPACE_MARGIN:
        return Observation(ALERT_KEY, None, False, FULL, f"{describe(target).capitalize()} has {_size(free)} free, "
                                                         f"less than another backup needs (about {_size(last_size)}).")
    return None


def check_health(session_factory: Callable[[], Session], now: datetime, probe: bool = True) -> None:
    """The hourly check: report the state of backups to the outage alerts."""
    with session_factory() as db:
        status = read_status(db)
        saved = options.raw(db)
    is_configured = bool(saved.get("location") and saved.get("age_recipient"))
    observation = health(status, now, is_configured, saved.get("schedule"))
    if observation is not None and observation.ok and probe:
        try:
            target = options.current_target_from(saved)
        except LocationUnreachable as exc:
            target, observation = None, Observation(ALERT_KEY, None, False, UNREACHABLE, str(exc))
        if target is not None:
            observation = _location_problem(target, status or {}) or observation
    if observation is not None:
        alerts.report(observation)
    elif (engine := alerts.current()) is not None:  # not watched (development): nothing stays open for it
        engine.forget(ALERT_KEY, None, "backups aren't set up")


def next_run_at(db: Session | None) -> datetime | None:
    """The next scheduled run, as naive UTC (None when backups aren't set up)."""
    saved = options.raw(db)
    if not (saved.get("location") and saved.get("age_recipient")):
        return None
    from backend.services.scheduler import scheduler

    planned = next((s.next_run_at for s in scheduler.status() if s.name == NIGHTLY_JOB and s.next_run_at), None)
    if planned is None:  # this process doesn't run the timed jobs: work it out from the schedule
        planned = options.next_run(saved.get("schedule") or {}, datetime.now())
    return planned.astimezone(UTC).replace(tzinfo=None)  # naive here means server local time


def _plan(schedule: dict) -> Callable[[datetime], datetime]:
    return lambda after: options.next_run(schedule, after)


def apply_schedule(db: Session) -> None:
    """A saved schedule takes effect now, without a restart."""
    from backend.services.scheduler import scheduler

    scheduler.reschedule(NIGHTLY_JOB, _plan(options.raw(db).get("schedule") or {}))


def jobs(session_factory: Callable[[], Session], *, sources: archive.Sources | None = None,
         now: Callable[[], datetime] = utcnow) -> list[Job]:
    started = threading.Event()  # set by the watch's first run, the one at start-up

    def nightly() -> None:
        with session_factory() as db:
            ready = configured(db)
        if ready:  # not set up: the hourly check says so
            run_backup(session_factory, None, now(), sources=sources, trigger="nightly")

    def watch() -> None:
        at_start = not started.is_set()
        started.set()
        with session_factory() as db:
            saved = options.raw(db)
            status = read_status(db)
        ready = bool(saved.get("location") and saved.get("age_recipient"))
        if at_start:
            try:
                target = options.current_target_from(saved) if ready else None
            except LocationUnreachable:
                target = None
            _leftovers_at_start(sources, target)
        if at_start and ready and _stale(status, now(), saved.get("schedule")):
            run_backup(session_factory, None, now(), sources=sources, trigger="start-up")
            return  # it reported its own result
        check_health(session_factory, now())

    try:
        with session_factory() as db:
            schedule = options.raw(db).get("schedule") or {}
    except SQLAlchemyError:
        schedule = {}
    return [Job(NIGHTLY_JOB, nightly, plan=_plan(schedule)),
            Job(WATCH_JOB, watch, every=WATCH_EVERY)]
