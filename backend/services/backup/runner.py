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

Back up now (`BackupOptions`, issue #25): everything or one organisation; saved to the location, kept for download,
or both; a label; and "keep", which takes it out of retention until it's unpinned (at most KEPT_MAX at once). Each
archive saved to a location gets a `BackupRecord` (who, why, label, kept, checksum). A run's progress (preparing,
encrypting, saving, with the size so far) is SystemSetting "backup_progress" while it runs, the size measured when
asked. A backup kept for download waits in <data folder>/backup-downloads (mode 700) until it's downloaded or an
hour has passed.

Everything here blocks (files, SQLite, SMTP, the network): call it from a thread in async code.
"""
import hashlib
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.models import BackupRecord, SystemSetting, Tenant, User
from backend.services import alerts, audit_service
from backend.services.alerts import Observation
from backend.services.backup import BackupError, archive, options
from backend.services.backup.targets import (
    BackupTarget,
    LocationFull,
    LocationUnreachable,
    archive_name,
    archive_org,
    archive_time,
    describe,
    is_archive_name,
    org_archive_name,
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
PROGRESS_KEY = "backup_progress"
KEPT_MAX = 10
KEPT_FULL = (f"{KEPT_MAX} backups are kept already, the most there can be. Unpin one you no longer need, then "
             "try again.")
DOWNLOADS = "backup-downloads"
DOWNLOAD_FOR = timedelta(hours=1)
FETCH_PREFIX = ".fetch-"  # a listed backup copied here from a share or a bucket, to send it

_running = threading.Lock()  # one backup at a time in this process (nightly, start-up or "Back up now")
_copying = threading.Lock()
# The run in progress in this process: its phase and the file (or folder) being written, measured when asked.
_current: dict = {}


@dataclass(frozen=True)
class BackupOptions:
    """What Back up now asked for. `organisation` set: a backup of that one organisation."""
    organisation: archive.Organisation | None = None
    destination: str = "location"  # "location", "download" or "both"
    label: str | None = None
    keep: bool = False
    user_id: int | None = None
    user_name: str | None = None

    @property
    def to_location(self) -> bool:
        return self.destination in ("location", "both")

    @property
    def to_download(self) -> bool:
        return self.destination in ("download", "both")

    def audit_view(self) -> dict:
        return {"scope": "organisation" if self.organisation else "everything",
                "organisation": None if self.organisation is None else
                {"id": self.organisation.id, "name": self.organisation.name},
                "destination": self.destination, "label": self.label, "keep": self.keep}


def organisation_of(db: Session, tenant_id: int) -> archive.Organisation | None:
    """The organisation to back up, with a name fit for its archive's (its subdomain, else its id)."""
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        return None
    slug = re.sub(r"[^a-z0-9-]+", "-", (tenant.subdomain or "").lower()).strip("-")[:63].strip("-")
    if not is_archive_name(org_archive_name(slug, datetime(2000, 1, 1))):
        slug = str(tenant.id)
    return archive.Organisation(tenant.id, tenant.name, slug)


@dataclass(frozen=True)
class BackupResult:
    ok: bool
    at: datetime  # when the run started (naive UTC); the archive is named after it
    size_bytes: int | None
    name: str | None
    detail: str
    problem: str | None = None  # "unreachable" or "full": the location's fault
    where: str = field(default="")
    sha256: str | None = None
    download: bool = False  # waiting in the downloads folder
    saved: bool = True  # put in the location (False: download only)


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


# ------------------------------------------------------------------ progress


def _folder_size(path: Path) -> int:
    total = 0
    for top, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(top, name)).st_size
            except OSError:
                pass
    return total


def _set_phase(session_factory: Callable[[], Session], phase: str, measure: Path | None = None,
               size: int | None = None, **start) -> None:
    """Move the run in progress to `phase` ("preparing", "encrypting", "saving"); `measure` is what's being
    written now (its size is the size so far)."""
    _current.update(start, phase=phase, measure=measure, size=size)
    value = {k: v for k, v in _current.items() if k != "measure"}
    value["bytes"] = progress_bytes()
    try:
        with session_factory() as db:
            _write(db, PROGRESS_KEY, value)
            db.commit()
    except SQLAlchemyError:
        log.warning("Backup: couldn't save the run's progress")


def progress_bytes() -> int | None:
    if _current.get("size") is not None:
        return _current["size"]
    path = _current.get("measure")
    try:
        if path is None or not path.exists():
            return None
        return _folder_size(path) if path.is_dir() else path.stat().st_size
    except OSError:
        return None


def _clear_progress(session_factory: Callable[[], Session]) -> None:
    _current.clear()
    try:
        with session_factory() as db:
            row = db.get(SystemSetting, PROGRESS_KEY)
            if row is not None:
                db.delete(row)
                db.commit()
    except SQLAlchemyError:
        log.warning("Backup: couldn't clear the run's progress")


def read_progress(db: Session) -> dict | None:
    """The run in progress: its phase, the size so far, when it started and what was asked for. None when no
    backup is running (a row left by a run that stopped with the process is ignored)."""
    if not is_running():
        return None
    value = _read(db, PROGRESS_KEY)
    if not isinstance(value, dict):
        return {"phase": "preparing", "bytes": None}
    return {**value, "bytes": progress_bytes() if _current else value.get("bytes")}


# ------------------------------------------------------------------ backups kept for download


def downloads_dir() -> Path:
    """Where a backup made for download waits (mode 700). Made when first needed."""
    from backend.services import identity

    path = identity.data_home() / DOWNLOADS
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise BackupError(f"{path} isn't a folder; move it away first.")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def waiting_download(name: str) -> Path | None:
    """A backup made for download that hasn't been downloaded yet (nor expired)."""
    if not is_archive_name(name):
        return None
    try:
        path = downloads_dir() / name
    except (BackupError, OSError):
        return None
    return path if path.is_file() and not path.is_symlink() else None


def remove_expired_downloads(now: float | None = None) -> None:
    """Backups made for download (and copies fetched to send) that are more than an hour old. Never raises."""
    before = (time.time() if now is None else now) - DOWNLOAD_FOR.total_seconds()
    try:
        entries = list(os.scandir(downloads_dir()))
    except (BackupError, OSError):
        return
    for entry in entries:
        try:
            ours = is_archive_name(entry.name) or entry.name.startswith(FETCH_PREFIX)
            if ours and entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_mtime < before:
                os.unlink(entry.path)
                log.info("Backups: removed %s, made for download and not downloaded within an hour", entry.name)
        except OSError as exc:
            log.warning("Backups: couldn't remove %s (%s)", entry.name, exc.strerror or type(exc).__name__)


def sha256_of(path: Path) -> str:
    with open(path, "rb") as reader:
        return hashlib.file_digest(reader, "sha256").hexdigest()


# ------------------------------------------------------------------ records: who, why, label, kept, checksum


def record_for(db: Session, name: str, where: str) -> BackupRecord | None:
    return db.scalar(select(BackupRecord).where(BackupRecord.name == name, BackupRecord.location == where))


def kept_names(db: Session, where: str) -> set[str]:
    return set(db.scalars(select(BackupRecord.name).where(BackupRecord.location == where,
                                                         BackupRecord.kept.is_(True))))


def kept_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(BackupRecord).where(BackupRecord.kept.is_(True))) or 0


def _save_record(session_factory: Callable[[], Session], result: "BackupResult", trigger: str,
                 manual: BackupOptions | None) -> bool:
    """Record the archive just saved. False when it was to be kept and couldn't be (the limit was reached)."""
    kept = True
    try:
        with session_factory() as db:
            row = record_for(db, result.name, result.where) or BackupRecord(name=result.name,
                                                                            location=result.where)
            row.created_at, row.trigger = result.at, trigger
            row.size_bytes, row.sha256 = result.size_bytes, result.sha256
            if manual is not None:
                row.label, row.requested_by_id, row.requested_by_name = manual.label, manual.user_id, manual.user_name
                org = manual.organisation
                row.scope = "organisation" if org else "everything"
                row.tenant_id, row.tenant_name = (org.id, org.name) if org else (None, None)
                # Kept only while there's room: the limit was checked when it was asked for, but one may have been
                # pinned since.
                if manual.keep:
                    kept = kept_count(db) < KEPT_MAX
                    if kept:
                        row.kept, row.kept_at, row.kept_by_id = True, utcnow(), manual.user_id
            db.add(row)
            db.commit()
    except SQLAlchemyError:
        log.exception("Backup: couldn't save the record of %s", result.name)
        return not (manual is not None and manual.keep)
    return kept


# ------------------------------------------------------------------ one run

SPACE_MARGIN = 64 * 1024 * 1024  # and at least a tenth of the data on top, for the archive's own overhead


def _data_size(sources: archive.Sources) -> int:
    """About what a backup copies: the database (and its write-ahead log), the .env and the files."""
    total = 0
    paths = [sources.database, sources.database.with_name(sources.database.name + "-wal")]
    if sources.env_file is not None:
        paths.append(sources.env_file)
    # Every organisation's recordings, kept in backups or not: an estimate on the safe side.
    for folder in (sources.knowledge, sources.failed_ingest, sources.waiting_audio, sources.recordings):
        if folder is not None:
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


def _organisation_size(sources: archive.Sources, tenant_id: int) -> int:
    """About what a backup of one organisation copies: the database (copied whole, then cut down) and its files."""
    total = 0
    paths = [sources.database, *archive._files_under(sources.knowledge / str(int(tenant_id)))]
    for folder in (sources.waiting_audio, sources.recordings):
        if folder is not None:
            paths.extend(archive._files_under(folder / str(int(tenant_id))))
    for path in paths:
        try:
            total += path.stat().st_size
        except OSError:
            pass
    return total


@dataclass(frozen=True)
class Room:
    where: str
    free: int | None  # None: the disk doesn't say
    need: int
    error: type[BackupError]

    @property
    def enough(self) -> bool:
        return self.free is None or self.free >= self.need

    def message(self) -> str:
        return (f"There isn't enough free space {self.where} for a backup: {_size(self.free or 0)} free, about "
                f"{_size(self.need)} needed. Free some space, then back up again.")


def room(sources: archive.Sources, target: BackupTarget | None, manual: BackupOptions | None = None
         ) -> tuple[int, list[Room]]:
    """The backup's expected size, and the free space each place it's written to has against what it needs.
    Staging holds the plain copies and the archive at once (about twice the data); the location (and the downloads
    folder) gets one sealed archive (up to the data's size, when it doesn't compress). On one disk the larger need
    counts: the plain copies are gone before the archive is copied. Raises OSError when it can't tell."""
    org = manual.organisation if manual else None
    data = _organisation_size(sources, org.id) if org else _data_size(sources)
    margin = max(SPACE_MARGIN, data // 10)
    staging_need, out_need = 2 * data + margin, data + margin
    staging_dir = sources.database.parent
    staging_dev = staging_dir.stat().st_dev
    places: list[Room] = [Room(f"beside the database ({staging_dir})", _free_space(staging_dir), staging_need,
                               BackupError)]
    if target is not None and (manual is None or manual.to_location):
        free_bytes = getattr(target, "free_bytes", None)
        folder = getattr(target, "root", None)
        target_free = free_bytes() if free_bytes is not None else None
        if folder is not None and free_bytes is not None and target_free is None \
                and str(folder) not in _unmeasured_logged:
            _unmeasured_logged.add(str(folder))
            log.warning("Backup: %s doesn't report its size, so its free space isn't checked", folder)
        where = f"in {describe(target)}" if folder is None else f"in the backup folder ({folder})"
        same = folder is not None and os.stat(folder).st_dev == staging_dev
        places.append(Room(where, target_free, out_need, LocationFull))
        if same:
            places = [Room(p.where, p.free, max(staging_need, out_need), p.error) for p in places]
    if manual is not None and manual.to_download:
        folder = downloads_dir()
        need = max(staging_need, out_need) if folder.stat().st_dev == staging_dev else out_need
        places.append(Room(f"in the downloads folder ({folder})", _free_space(folder), need, BackupError))
    return data, places


def _check_room(sources: archive.Sources, target: BackupTarget | None, manual: BackupOptions | None = None) -> None:
    """Fail before anything is written when a place the run writes to can't hold it (see `room`). A disk that
    reports no size isn't checked."""
    try:
        _, places = room(sources, target, manual)
    except OSError:
        return  # can't tell: let the run itself say what's wrong
    for place in places:
        if not place.enough:
            raise place.error(place.message())


def _prune(target: BackupTarget, name: str, keep: dict, now: datetime, kept: frozenset[str] = frozenset()
           ) -> list[str]:
    """Remove older archives by the retention rule; never the archive just written, whatever the clock did, nor a
    kept one. A count is of the archives like the one just written: the whole server's, or that organisation's
    (kept ones aren't counted). Returns what was removed."""
    series = archive_org(name)
    others = [n for n in target.list() if n != name and n not in kept]
    if keep.get("by") == "days":
        cutoff = now - timedelta(days=int(keep.get("days", 30)))
        old = [n for n in others if (archive_time(n) or now) < cutoff]
    else:
        count = int(keep.get("count", 14))
        alike = [n for n in others if archive_org(n) == series]
        old = alike[:max(0, len(alike) + 1 - count)]
    for archive_file in old:
        target.delete(archive_file)
    return old


def _is_full(manual: BackupOptions | None) -> bool:
    """A whole-server backup saved to the location: the kind the schedule makes, that the outage alerts watch."""
    return manual is None or (manual.organisation is None and manual.to_location)


def _attempt(target: BackupTarget | None, now: datetime, sources: archive.Sources | None, recipient: str,
             keep: dict, manual: BackupOptions | None = None, kept: frozenset[str] = frozenset(),
             session_factory: Callable[[], Session] | None = None) -> BackupResult:
    org = manual.organisation if manual else None
    name = org_archive_name(org.subdomain, now) if org else archive_name(now)
    to_location = manual is None or manual.to_location
    to_download = manual is not None and manual.to_download
    where = describe(target) if to_location else "a download"

    def phase(step: str, measure: Path | None = None, size: int | None = None) -> None:
        if session_factory is not None:
            _set_phase(session_factory, step, measure, size)

    try:
        archive.recipient(recipient)  # a bad key fails before the database is copied
        sources = sources or archive.Sources.from_settings()
        remove_leftovers(sources.database.parent, target if to_location else None)
        if not sources.database.is_file():
            raise BackupError(f"The database file {sources.database} doesn't exist.")
        _check_room(sources, target if to_location else None, manual)
        # Staged beside the database: room for its copy where the database itself fits, and never on the NAS.
        with tempfile.TemporaryDirectory(prefix=STAGING_PREFIX, dir=sources.database.parent) as tmp:
            phase("preparing", Path(tmp))
            plain = (archive.build_organisation(Path(tmp), org, sources=sources) if org else
                     archive.build(Path(tmp), sources=sources, recipient_text=recipient))
            phase("encrypting", plain.with_name(plain.name + ".age"))
            sealed = archive.encrypt(plain, recipient)
            plain.unlink()
            size = sealed.stat().st_size
            checksum = sha256_of(sealed)
            if to_location:
                folder = getattr(target, "root", None)
                phase("saving", Path(folder) / f"{name}.part" if folder is not None else None,
                      None if folder is not None else size)
                target.put(name, sealed)
            if to_download:
                phase("saving", size=size)
                _keep_for_download(sealed, name)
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

    if to_location and to_download:
        detail = f"Saved {_size(size)} as {name}. A copy is ready to download for an hour."
    elif to_download:
        detail = f"Made {_size(size)} as {name}, ready to download for an hour."
    else:
        detail = f"Saved {_size(size)} as {name}."
    if to_location:
        try:
            _prune(target, name, keep, now, kept)
        except (OSError, BackupError, ValueError) as exc:
            log.warning("Backup: couldn't remove older archives: %s", exc)
            detail += " Older copies couldn't be removed; see the server log."
    if org is not None:
        detail += " It holds this organisation's data only, without the server's settings or keys."
    elif sources.env_file is None or not sources.env_file.is_file():
        detail += " No .env was found to include."
    elif not archive.env_holds_key(sources.env_file, settings.db_encrypt_key):
        detail += " The .env doesn't hold the database key in use: keep DB_ENCRYPT_KEY safe separately."
    return BackupResult(True, now, size, name, detail, None, where, checksum, to_download, to_location)


def _keep_for_download(sealed: Path, name: str) -> None:
    """Copy the sealed archive into the downloads folder: written under a temporary name, then renamed, so a
    download never sends half of it."""
    folder = downloads_dir()
    part = folder / f"{FETCH_PREFIX}{name}.part"
    try:
        part.unlink(missing_ok=True)
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as out, open(sealed, "rb") as src:
            shutil.copyfileobj(src, out, 1024 * 1024)
        os.replace(part, folder / name)
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise BackupError(f"Couldn't keep the backup for download in {folder}: "
                          f"{exc.strerror or type(exc).__name__}") from exc


def _record(session_factory: Callable[[], Session], result: BackupResult, trigger: str,
            requested_by: int | None, manual: BackupOptions | None = None) -> None:
    try:
        with session_factory() as db:
            previous = read_status(db) or {}
            full = _is_full(manual)
            value = {"at": result.at.isoformat(), "ok": result.ok, "size_bytes": result.size_bytes,
                     "name": result.name, "detail": result.detail, "problem": result.problem,
                     "last_success_at": (result.at.isoformat() if result.ok and full
                                         else previous.get("last_success_at")),
                     "sha256": result.sha256, "trigger": trigger, "saved": result.saved,
                     # What the outage alerts watch: the last whole-server backup to the location.
                     "health": ({"ok": result.ok, "problem": result.problem, "detail": result.detail,
                                 "size_bytes": result.size_bytes} if full else
                                previous["health"] if "health" in previous else _health_of(previous) or {})}
            if manual is not None:
                value.update(manual.audit_view(), by=manual.user_name)
            if result.ok and result.download:
                value["download"] = {"name": result.name, "sha256": result.sha256, "size_bytes": result.size_bytes,
                                     "until": (utcnow() + DOWNLOAD_FOR).isoformat(timespec="seconds")}
            _write(db, STATUS_KEY, value)
            runs = [{"at": value["at"], "ok": result.ok, "size_bytes": result.size_bytes, "name": result.name,
                     "detail": result.detail, "trigger": trigger, "where": result.where}, *read_history(db)]
            _write(db, HISTORY_KEY, {"runs": runs[:HISTORY_LENGTH]})
            if not result.ok:
                actor = db.get(User, requested_by) if requested_by is not None else None
                details = {"detail": result.detail, "trigger": trigger}
                if manual is not None:
                    details["options"] = manual.audit_view()
                audit_service.record(db, "backup.failed", actor=actor, tenant_id=None, outcome="failure",
                                     details=details)
            db.commit()
    except SQLAlchemyError:
        log.exception("Backup: couldn't save the result of this run (%s)", "ok" if result.ok else "failed")


def _health_of(status: dict) -> dict | None:
    """A status saved before `health` existed: its own result was a whole-server run's."""
    if not status or "ok" not in status:
        return None
    return {k: status.get(k) for k in ("ok", "problem", "detail", "size_bytes")}


def _observation(result: BackupResult) -> Observation:
    title = {"unreachable": UNREACHABLE, "full": FULL}.get(result.problem or "", FAILED)
    return Observation(ALERT_KEY, None, result.ok, title, result.detail)


def _notify(session_factory: Callable[[], Session], result: BackupResult, trigger: str, notify: dict,
            manual: BackupOptions | None = None) -> None:
    """Email how the run went to the chosen addresses (every super admin when none are chosen). Never raises."""
    if result.ok and notify.get("failures_only", True):
        return
    from backend.services.notifications import Notice, Recipient, channels, notify_operators
    from backend.services.public_links import public_url

    what, about = "backup", []
    if manual is not None:
        what = f"backup of {manual.organisation.name}" if manual.organisation else "backup of everything"
        about.append(f"Taken before an update, started by {manual.user_name or 'a super admin'}." if trigger == "update"
                     else f"Started by {manual.user_name or 'a super admin'} with Back up now.")
        if manual.label:
            about.append(f"Label: {manual.label}")
    kind = "manual" if manual is not None and trigger != "update" else trigger
    if result.ok:
        notice = Notice(subject="Keevah backup finished", severity="info",
                        lines=[f"The {kind} {what} at {_when(result.at)} finished.", *about, result.detail],
                        link=public_url("/system#backups"))
    else:
        notice = Notice(subject="Keevah backup failed", severity="critical",
                        lines=[f"The {kind} {what} at {_when(result.at)} failed.", *about, result.detail,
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
               trigger: str = "nightly", requested_by: int | None = None,
               manual: BackupOptions | None = None) -> BackupResult | None:
    """Back up now (`now` is naive UTC): build, encrypt to the age key, put it in the target (None: the one in
    Settings → Backups) and/or keep it for download (`manual`), apply the retention rule (never to kept backups),
    then store the result, its history and its record, audit a failure (`backup.failed`), report it to the outage
    alerts (whole-server backups to the location only) and email it. Returns None, doing nothing, when another
    backup is already running in this process."""
    if not _running.acquire(blocking=False):
        log.info("Backup: one is already running; skipping this %s run", trigger)
        return None
    try:
        with session_factory() as db:
            saved = options.raw(db)
        rule = {"by": "count", "count": keep} if isinstance(keep, int) else (keep or saved.get("keep") or {})
        to_location = manual is None or manual.to_location
        _set_phase(session_factory, "preparing", started_at=now.isoformat(), trigger=trigger,
                   **(manual.audit_view() if manual else {}), by=manual.user_name if manual else None)
        result = None
        if target is None and to_location:
            try:
                target = options.current_target_from(saved)
            except LocationUnreachable as exc:
                result = BackupResult(False, now, None, None, str(exc), "unreachable")
        if result is None:
            kept: frozenset[str] = frozenset()
            if target is not None and to_location:
                with session_factory() as db:
                    kept = frozenset(kept_names(db, describe(target)))
            result = (_attempt(target, now, sources, recipient or saved.get("age_recipient") or "", rule, manual,
                               kept, session_factory)
                      if target is not None or not to_location else
                      BackupResult(False, now, None, None, f"{NOT_SET_UP}. {NOT_SET_UP_DETAIL}"))
        if result.ok and result.saved and not _save_record(session_factory, result, trigger, manual):
            result = replace(result, detail=f"{result.detail} It couldn't be kept: {KEPT_FULL}")
        if result.ok:
            log.info("Backup (%s): %s", trigger, result.detail)
        else:
            log.error("Backup (%s) failed: %s", trigger, result.detail)
        _record(session_factory, result, trigger, requested_by, manual)
    finally:
        _clear_progress(session_factory)
        _running.release()
    if _is_full(manual):  # may email (slowly): outside the lock, so it never holds up the next run
        alerts.report(_observation(result))
    _notify(session_factory, result, trigger, saved.get("notify") or {}, manual)
    return result


def requested_backup(user_id: int, manual: BackupOptions | None = None) -> None:
    """"Back up now" (a background task after the request is answered)."""
    from backend.database import SessionLocal

    run_backup(SessionLocal, None, utcnow(), trigger="requested", requested_by=user_id, manual=manual)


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
            records = {r.name: r for r in db.scalars(select(BackupRecord).where(BackupRecord.location == where))}
            for entry in entries:
                run = by_name.get(entry.name, {})
                made = archive_time(entry.name)
                items.append({"name": entry.name, "at": made.isoformat() if made else None,
                              "size_bytes": entry.size, "ok": True,
                              **_described(records.get(entry.name), run.get("trigger"), entry.name)})
            # Records of archives that are gone (retention, or removed by hand) go too: a kept one would hold a
            # place for good.
            gone = set(records) - {e.name for e in entries} if hasattr(target, "entries") else set()
            if gone:
                db.execute(delete(BackupRecord).where(BackupRecord.location == where, BackupRecord.name.in_(gone)))
                db.commit()
    except (BackupError, OSError) as exc:
        error = str(exc) if isinstance(exc, BackupError) else (exc.strerror or type(exc).__name__)
    failures = [{"name": None, "at": r.get("at"), "size_bytes": None, "ok": False, "trigger": r.get("trigger"),
                 "manual": r.get("trigger") == "requested", "detail": r.get("detail")}
                for r in history if r.get("ok") is False]
    rows = sorted(items + failures, key=lambda r: r.get("at") or "", reverse=True)
    return {"location": where, "items": rows, "error": error, "kept": sum(1 for i in items if i["kept"]),
            "kept_max": KEPT_MAX}


def _described(record: BackupRecord | None, trigger: str | None, name: str) -> dict:
    """What a listed archive's record says. With none, it's shown as a scheduled backup with no label."""
    org = archive_org(name)
    if record is None:
        return {"trigger": trigger, "manual": trigger == "requested", "label": None, "by": None, "kept": False,
                "scope": "organisation" if org else "everything", "organisation": None, "sha256": None}
    return {"trigger": record.trigger, "manual": record.trigger == "requested", "label": record.label,
            "by": record.requested_by_name, "kept": record.kept,
            "scope": record.scope, "organisation": record.tenant_name, "sha256": record.sha256}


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
    watched = status["health"] if isinstance(status.get("health"), dict) else status
    if watched.get("ok") is False:
        title = {"unreachable": UNREACHABLE, "full": FULL}.get(watched.get("problem") or "", FAILED)
        return Observation(ALERT_KEY, None, False, title, watched.get("detail") or "")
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
    watched = status["health"] if isinstance(status.get("health"), dict) else status
    last_size = watched.get("size_bytes") or 0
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
        remove_expired_downloads()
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
