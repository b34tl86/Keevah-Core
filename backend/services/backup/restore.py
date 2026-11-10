"""Restoring from the dashboard: upload or pick a backup, check it with the private key, then hand it to the helper.

Keevah can't replace the database it's running on, so the last step happens outside it, as updates do:
- on a server set up with scripts/install.sh, the restore helper (keevah-restore.path starts root's
  keevah-restore when the backend writes UPDATE_DIR/request/restore.json): it stops Keevah, swaps the files in as
  the service user (scripts/restore_backup.py --staged), starts Keevah and puts everything back if it doesn't come
  up;
- in the packaged app, the launcher, which watches <data folder>/restore/request.json.

Everything lives in <data folder>/restore/ (mode 700): uploads/ (one upload at a time, written in chunks at the
offset the server expects, never past the size given at the start), staged/ (the checked, prepared backup) and
the launcher's request and status. The private key is used once, in memory, to decrypt; it's never stored.
"""
import json
import logging
import os
import re
import secrets
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from backend.services import identity, licence
from backend.services.backup import BackupError, archive, options
from backend.services.backup.targets import archive_org

log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 50 * 1024 ** 3  # far more than any Keevah backup; the free space is checked too
MAX_CHUNK_BYTES = 8 * 1024 * 1024
UPLOAD_ID = re.compile(r"[0-9a-f]{32}")
REQUEST_NAME = "restore.json"
HELPER_MARKER = "restore-helper"  # written by scripts/install.sh beside the updater's files
STATUS_NAME = "restore-status.json"
LAUNCHER_ENV = "KEEVAH_LAUNCHER"


class RestoreRefused(BackupError):
    """A restore step that can't go on, with a reason fit for the dashboard."""


def home() -> Path:
    return identity.data_home() / "restore"


def _private_dir(path: Path) -> Path:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise RestoreRefused(f"{path} isn't a folder; move it away first.")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def uploads() -> Path:
    return _private_dir(_private_dir(home()) / "uploads")


def staged() -> Path:
    return home() / "staged"


# ------------------------------------------------------------------ who swaps the files in


def helper() -> str | None:
    """'linux' (the installer's restore helper), 'launcher' (the packaged app) or None (restore by hand)."""
    from backend.services import updates

    folder = updates.update_dir()
    if folder is not None and (folder / "request").is_dir() and (folder / HELPER_MARKER).is_file():
        return "linux"
    if os.environ.get(LAUNCHER_ENV) == "1":
        return "launcher"
    return None


def _request_path(kind: str) -> Path:
    from backend.services import updates

    return (updates.update_dir() / "request" / REQUEST_NAME) if kind == "linux" else home() / "request.json"


def _status_path(kind: str | None) -> Path | None:
    from backend.services import updates

    if kind == "linux":
        return updates.update_dir() / STATUS_NAME
    if kind == "launcher":
        return home() / "status.json"
    return None


def read_status() -> dict | None:
    path = _status_path(helper())
    try:
        value = json.loads(path.read_text(encoding="utf-8")) if path else None
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def pending() -> bool:
    kind = helper()
    return kind is not None and _request_path(kind).is_file()


# ------------------------------------------------------------------ uploads


def start_upload(size: int) -> str:
    """Make room for one upload of `size` bytes (any earlier upload is removed). Returns its id."""
    if size <= 0 or size > MAX_UPLOAD_BYTES:
        raise RestoreRefused(f"A backup file must be between 1 byte and {MAX_UPLOAD_BYTES // 1024 ** 3} GB.")
    folder = uploads()
    for entry in folder.iterdir():
        if entry.is_file() or entry.is_symlink():
            entry.unlink()
    free = shutil.disk_usage(folder).free
    if free < size * 3:  # the file, its decrypted copy and the unpacked files
        raise RestoreRefused("There isn't enough free space on this server to check a backup this size "
                             f"(about {size * 3 // 1024 ** 2} MB needed).")
    upload_id = secrets.token_hex(16)
    (folder / f"{upload_id}.json").write_text(json.dumps({"size": size}), encoding="utf-8")
    fd = os.open(folder / f"{upload_id}.part", os.O_WRONLY | os.O_CREAT | os.O_EXCL
                 | getattr(os, "O_NOFOLLOW", 0), 0o600)
    os.close(fd)
    return upload_id


def _upload_paths(upload_id: str) -> tuple[Path, int]:
    if not UPLOAD_ID.fullmatch(upload_id or ""):
        raise RestoreRefused("That upload isn't known.")
    folder = uploads()
    part, meta = folder / f"{upload_id}.part", folder / f"{upload_id}.json"
    if part.is_symlink() or not part.is_file() or not meta.is_file():
        raise RestoreRefused("That upload isn't known; start it again.")
    try:
        size = int(json.loads(meta.read_text(encoding="utf-8"))["size"])
    except (OSError, ValueError, KeyError, TypeError):
        raise RestoreRefused("That upload isn't known; start it again.") from None
    return part, size


def add_chunk(upload_id: str, offset: int, data: bytes) -> int:
    """Append one chunk at `offset`, which must be where the file ends now. Returns the bytes received so far."""
    part, size = _upload_paths(upload_id)
    have = part.stat().st_size
    if offset != have:
        raise RestoreRefused(f"Expected the part starting at byte {have}.")
    if len(data) > MAX_CHUNK_BYTES or have + len(data) > size:
        raise RestoreRefused("That's more than the file's size.")
    fd = os.open(part, os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "ab") as out:
        out.write(data)
    return have + len(data)


def _uploaded(upload_id: str) -> Path:
    part, size = _upload_paths(upload_id)
    if part.stat().st_size != size:
        raise RestoreRefused("The upload isn't finished yet.")
    return part


# ------------------------------------------------------------------ checking one


def verify(db: Session, *, upload_id: str | None, backup_name: str | None, key_text: str) -> dict:
    """Decrypt the uploaded or listed backup with the private key (used here, never stored), check every file,
    prepare it for this server (see scripts/restore_backup.prepare) and keep it in staged/. Returns what's in it."""
    from scripts import restore_backup as tool

    if backup_name and archive_org(backup_name):
        raise RestoreRefused(archive.ORG_RESTORE_REFUSED)  # an uploaded one is refused once its manifest is read
    try:
        identities = tool.identities_from_text(key_text)
    except tool.RestoreError as exc:
        raise RestoreRefused(str(exc)) from None
    target_dir = staged()
    if target_dir.exists():
        shutil.rmtree(target_dir)
    _private_dir(home())
    work = Path(tempfile.mkdtemp(prefix=".check-", dir=home()))
    try:
        if upload_id:
            sealed = _uploaded(upload_id)
        else:
            target = options.current_target(db)
            if target is None or not backup_name:
                raise RestoreRefused("Pick a backup from the list, or upload one.")
            sealed = work / "backup.age"
            target.get(backup_name, sealed)
        plain = work / "backup.tar.gz"
        tool.decrypt(sealed, plain, identities)
        content = work / "staged"
        manifest = archive.read_verified(plain, content)
        plain.unlink()
        tool.check_database(content / archive.MEMBERS["database"])
        manifest = tool.prepare(content, manifest, root(), identities)
        os.replace(content, target_dir)
    except (tool.RestoreError, archive.ArchiveError) as exc:
        raise RestoreRefused(str(exc)) from None
    except ValueError as exc:  # a name that isn't a backup's
        raise RestoreRefused(str(exc)) from None
    finally:
        del identities
        shutil.rmtree(work, ignore_errors=True)
    if upload_id:
        shutil.rmtree(uploads(), ignore_errors=True)
    return summary(manifest)


def _packaged() -> bool:
    return (identity.data_home() / identity.PACKAGED_ENV).is_file()


def root() -> Path:
    """The Keevah folder a restore writes into: the project folder, or the packaged app's data folder."""
    from backend.config import PROJECT_DIR

    return identity.data_home() if _packaged() else PROJECT_DIR


def summary(manifest: dict) -> dict:
    decision = manifest.get("restore") or {}
    files = manifest.get("files") or {}
    return {
        "created_at": manifest.get("created_at"),
        "app_version": manifest.get("app_version"),
        "edition": licence.label(manifest.get("edition") or "self-hosted"),
        "server_id": manifest.get("server_id"),
        "same_server": bool(decision.get("same_server", True)),
        "files": len(files),
        "knowledge_files": sum(1 for n in files if n.startswith(archive.MEMBERS["knowledge"] + "/")),
        "secrets": decision.get("secrets"),
    }


def staged_summary() -> dict | None:
    folder = staged()
    try:
        manifest = json.loads((folder / archive.MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return summary(manifest) if isinstance(manifest, dict) else None


def discard() -> None:
    shutil.rmtree(staged(), ignore_errors=True)
    shutil.rmtree(home() / "uploads", ignore_errors=True)


# ------------------------------------------------------------------ handing it to the helper


def request(user_id: int, now: datetime) -> str:
    """Write the restore request for the helper. The staged backup is checked again first."""
    kind = helper()
    if kind is None:
        raise RestoreRefused("This server has no restore helper (it wasn't set up with the installer). Restore "
                             "from the command line: scripts/restore_backup.py.")
    folder = staged()
    try:
        archive.check_staged(folder)
    except archive.ArchiveError as exc:
        raise RestoreRefused(str(exc)) from None
    path = _request_path(kind)
    if path.parent.is_symlink() or not path.parent.is_dir():
        raise RestoreRefused("The restore helper's request folder is missing. Run the installer again.")
    run_id = secrets.token_hex(8)
    body = json.dumps({"id": run_id, "staged": str(folder), "root": str(root()), "requested_by": user_id,
                       "at": now.isoformat()})
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".restore-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(body)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
    return run_id


def report_outcome(db: Session) -> None:
    """At start-up: audit how the last restore went, once (the restored database never saw it asked for)."""
    from backend.models import SystemSetting, User
    from backend.services import audit_service

    status = read_status()
    if not status or not status.get("id") or status.get("outcome") is None:
        return
    row = db.get(SystemSetting, "restore_reported")
    if row is not None and row.value.get("id") == status["id"]:
        return
    ok = status.get("outcome") == "succeeded"
    by = status.get("requested_by")
    actor = db.get(User, by) if isinstance(by, int) else None
    audit_service.record(db, "backup.restore_completed" if ok else "backup.restore_failed", actor=actor,
                         tenant_id=None, outcome="success" if ok else "failure",
                         details={"detail": status.get("detail")})
    if row is None:
        db.add(SystemSetting(key="restore_reported", value={"id": status["id"]}))
    else:
        row.value = {"id": status["id"]}
    db.commit()
