"""Call recording (#32): the rules for switching it on, storing the files, and deleting them again.

Files go when their organisation's keep days are up (the call log stays), when their call log is deleted (data
retention, a caller's erasure, Clear history) and with their organisation. A file the disk won't delete is logged,
never raised into what deleted it; the daily job (`purge_expired`) keeps a recording's link until its file is gone,
so it tries again. Nothing deletes a recording for not being linked: a wrong or empty database must never cost them.

Recording needs the AI notice to tell callers the call is recorded (the default wording says only "transcribed", so
the organisation rewords it first), and this server needs ffmpeg to turn the call's audio into a file.
"""
import base64
import binascii
import logging
import secrets
import shutil
import struct
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.fernet import InvalidToken
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.config import settings
from backend.services import ai_notice
from backend.services.crypto import decrypt_bytes, encrypt_bytes

log = logging.getLogger(__name__)

NEEDS_NOTICE = "Add that the call is recorded to the AI notice first."
KEEP_NOTICE = ("Turn off call recording before removing 'recorded' from the AI notice or switching the notice off: "
               "callers must be told while recording is on.")
KEEP_NOTICE_DEFAULT = ("Turn off call recording first: after this change callers would hear the standard AI notice, "
                       "which doesn't say the call is recorded.")
NEEDS_FFMPEG = "This server can't record calls yet: install ffmpeg."


def problem(tenant, ffmpeg_present: bool) -> str | None:
    """Why `tenant` can't switch call recording on, in plain words; None when it can. The notice is judged as the
    callers hear it (the organisation's own wording, or the default it falls back to), on its own words: the names
    filled into it don't count. The notice must be on."""
    if not ai_notice.tells_recorded(tenant):
        return NEEDS_NOTICE
    if not ffmpeg_present:
        return NEEDS_FFMPEG
    return None


# ------------------------------------------------------------------ storing a recording

MAX_BYTES = 60 * 1024 * 1024  # a recording bigger than this is dropped; the call's record is still saved
TOO_BIG_NOTE = "too big to keep"
BAD_DATA_NOTE = "recording unreadable"
NOTE_MAX = 120
MAX_SECONDS = 86400
_HEX = frozenset("0123456789abcdef")


def folder(tenant_id: int) -> Path:
    return Path(settings.recordings_dir) / str(int(tenant_id))


def new_name() -> str:
    return secrets.token_hex(32)


def path(tenant_id: int, name: str) -> Path:
    if not isinstance(name, str) or len(name) != 64 or not _HEX.issuperset(name):
        raise ValueError("Not a recording name")
    return folder(tenant_id) / f"{name}.opus.enc"


def save(tenant_id: int, opus: bytes) -> str:
    """Keep `opus` encrypted under a new random name; written to a .part file first, so a half-written recording is
    never mistaken for a whole one."""
    name = new_name()
    target = path(tenant_id, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    try:
        part.write_bytes(encrypt_bytes(opus))
        part.replace(target)
    finally:
        with suppress(OSError):
            part.unlink()
    return name


def read(tenant_id: int, name: str) -> bytes | None:
    try:
        return decrypt_bytes(path(tenant_id, name).read_bytes())
    except (ValueError, OSError, InvalidToken):
        return None


def delete(tenant_id: int, name: str) -> None:
    with suppress(ValueError, OSError):
        path(tenant_id, name).unlink()


def used_bytes(tenant_id: int | None = None) -> int:
    root = folder(tenant_id) if tenant_id is not None else Path(settings.recordings_dir)
    try:
        return sum(p.stat().st_size for p in root.rglob("*.opus.enc"))
    except OSError:
        return 0


# ------------------------------------------------------------------ deleting, retention and storage

BATCH_SIZE = 500  # call logs read per transaction by the retention sweep
PART_GRACE = timedelta(days=1)  # a .part file this old is a write that never finished (a save takes seconds)
USED_TTL_SECONDS = 300  # System health reads the recordings' size at most this often (it walks every file)
_used_cache: dict = {}
LOW_FREE_SHARE = 0.10
LOW_FREE_BYTES = 5 * 1024**3


def remove(tenant_id: int, name: str) -> bool:
    """Delete one recording's file. True when it's gone (or never was); False, logged, when the disk refused, so
    the caller keeps what it knows and tries again on the next run. Never raises."""
    try:
        target = path(tenant_id, name)
    except ValueError:
        return True  # not a recording's name: there's no file to delete
    try:
        target.unlink(missing_ok=True)
        return True
    except OSError as exc:
        log.warning("Couldn't delete a call recording of organisation %s (%s); tried again on the next run",
                    int(tenant_id), exc.strerror or type(exc).__name__)
        return False


def remove_later(tenant_id: int, names) -> Callable[[], None]:
    """What to run once the call logs naming `names` are committed as deleted. A file it can't delete is logged and
    stays (nothing deletes a recording just because no call log links to it)."""
    names = [n for n in names if n]

    def run() -> None:
        for name in names:
            remove(tenant_id, name)
    return run


def remove_organisation(tenant_id: int) -> None:
    """Delete a removed organisation's whole recordings folder. Logged, never raised."""
    target = folder(tenant_id)  # int(tenant_id): never anywhere but a child of the recordings folder
    if not target.is_dir() or target.is_symlink():
        return
    try:
        shutil.rmtree(target)
    except OSError as exc:
        log.warning("Couldn't delete a removed organisation's call recordings in %s (%s)", target,
                    exc.strerror or type(exc).__name__)


def storage_status() -> dict:
    """The recordings' size and the free space on their disk; `low` under 10 percent or 5 GB free."""
    where = Path(settings.recordings_dir)
    while not where.exists() and where.parent != where:
        where = where.parent
    usage = shutil.disk_usage(where)
    low = bool(usage.total) and (usage.free < usage.total * LOW_FREE_SHARE or usage.free < LOW_FREE_BYTES)
    return {"used_bytes": _used_cached(), "free_bytes": usage.free, "low": low}


def _used_cached() -> int:
    key, at = settings.recordings_dir, time.monotonic()
    if _used_cache.get("key") != key or at - _used_cache.get("at", float("-inf")) >= USED_TTL_SECONDS:
        _used_cache.update(key=key, at=at, value=used_bytes())
    return _used_cache["value"]


def purge_expired(session_factory: Callable[[], Session], now: datetime | None = None) -> int:
    """The daily job: delete recordings older than their organisation's keep days, clearing the call log's link (the
    call log stays), then half-written .part files. A file the disk won't delete keeps its link and is tried again
    next run. Returns how many recordings were deleted."""
    from backend.database import utcnow
    from backend.models import CallLog, Tenant

    now = now or utcnow()
    with session_factory() as db:
        periods = db.execute(select(Tenant.id, Tenant.call_recording_keep_days)
                             .where(Tenant.call_recording_keep_days.is_not(None))).all()
    deleted = 0
    for tenant_id, keep_days in periods:
        cutoff = now - timedelta(days=keep_days)
        after = 0
        while True:
            with session_factory() as db:
                rows = db.execute(select(CallLog.id, CallLog.recording_name).where(
                    CallLog.tenant_id == tenant_id, CallLog.recording_name.is_not(None),
                    CallLog.started_at < cutoff, CallLog.id > after).order_by(CallLog.id).limit(BATCH_SIZE)).all()
                if not rows:
                    break
                after = rows[-1].id  # a file that stays is passed over this run, not tried forever
                gone = [row.id for row in rows if remove(tenant_id, row.recording_name)]
                if gone:
                    db.execute(update(CallLog).where(CallLog.tenant_id == tenant_id, CallLog.id.in_(gone))
                               .values(recording_name=None, recording_seconds=None, recording_note=None))
                    db.commit()
                deleted += len(gone)
    _remove_half_written()
    if deleted:
        log.info("Call recording retention: deleted %s recordings", deleted)
    return deleted


def _remove_half_written() -> None:
    """Delete .part files more than PART_GRACE old: writes that never finished (save() renames a whole one at once).
    A .part is never linked to a call, so this needs no database, and never touches a recording."""
    root = Path(settings.recordings_dir)
    if not root.is_dir():
        return
    before = time.time() - PART_GRACE.total_seconds()
    for entry in sorted(root.iterdir()):
        if not (entry.name.isascii() and entry.name.isdigit()) or entry.is_symlink() or not entry.is_dir():
            continue
        try:
            for file in entry.glob("*.part"):
                if not file.is_symlink() and file.is_file() and file.stat().st_mtime < before:
                    file.unlink()
        except OSError as exc:
            log.warning("Couldn't clear half-written call recordings of organisation %s (%s)", entry.name,
                        exc.strerror or type(exc).__name__)


def decode(payload: str) -> tuple[bytes | None, str | None]:
    """The recording's bytes from the ingest payload's base64, or (None, why) when it can't be kept."""
    if len(payload) > MAX_BYTES * 4 // 3 + 8:  # judged before decoding: a huge string is never expanded
        return None, TOO_BIG_NOTE
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return None, BAD_DATA_NOTE
    if not data:
        return None, BAD_DATA_NOTE
    if len(data) > MAX_BYTES:
        return None, TOO_BIG_NOTE
    return data, None


def seconds_of(opus: bytes, fallback: int) -> int:
    """Length from the last Ogg page's granule position (48 kHz for Opus); `fallback` when it can't be read."""
    at = opus.rfind(b"OggS")
    if at >= 0 and len(opus) >= at + 14:
        granule = struct.unpack_from("<q", opus, at + 6)[0]
        seconds = round(granule / 48000) if granule > 0 else 0
        if 0 < seconds <= MAX_SECONDS:  # the granule is the sender's word: an absurd one is not believed
            return seconds
    return fallback


def block(log) -> dict | None:
    """What the call's detail says about its recording; None when nothing was recorded or said about it."""
    if log.recording_name:
        return {"state": "recorded", "seconds": log.recording_seconds, "reason": log.recording_note}
    if log.recording_note:
        return {"state": "not_recorded", "seconds": None, "reason": log.recording_note}
    return None
