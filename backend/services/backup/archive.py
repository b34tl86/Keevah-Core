"""The backup archive: what goes in, how it's sealed, and how a restore checks it before trusting a byte of it.

An archive is a gzipped tar of:
- `database.db`: a snapshot taken with SQLite's online backup API (one consistent moment, safe while the app
  writes), switched out of WAL mode so it's one self-contained file, and passing `PRAGMA integrity_check`;
- `.env`, the settings file the app was started with (it holds DB_ENCRYPT_KEY, so the backup's private key is all
  a restore needs);
- `knowledge/…`, the uploaded knowledge files (`settings.knowledge_dir`, already encrypted with DB_ENCRYPT_KEY);
- `failed_ingest/…`, call records the telephony service couldn't deliver (`logs/failed_ingest`);
- `manifest.json`: the format version, where each part lived, every file's sha256 and a fingerprint of
  DB_ENCRYPT_KEY (the first 16 hex characters of its sha256), so a restore can tell the right key from a wrong one.

It's then encrypted to an age public key. Plain copies only ever exist in a staging folder of mode 700 that the
caller removes. This module reads Keevah's settings only inside `build` / `Sources.from_settings`, never at import:
the restore script runs it on machines without a `.env`.
"""
import gzip
import hashlib
import io
import json
import os
import shutil
import sqlite3
import tarfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pyrage
from pyrage import x25519

from backend.services.backup import BackupError

MANIFEST = "manifest.json"
MANIFEST_VERSION = 1
# Each part's name inside the archive. Restores accept these names and nothing else.
MEMBERS = {"database": "database.db", "env": ".env", "knowledge": "knowledge", "failed_ingest": "failed_ingest"}
FOLDERS = ("knowledge", "failed_ingest")
PROJECT_DIR = Path(__file__).resolve().parents[3]
CHUNK = 1024 * 1024
DAMAGED = (tarfile.TarError, EOFError, zlib.error, gzip.BadGzipFile)  # a broken archive, not a full disk


class ArchiveError(BackupError):
    pass


@dataclass(frozen=True)
class Sources:
    """What a backup copies. `root` is the Keevah folder: paths inside it are recorded relative to it, so a restore
    can put each part back in the same place under another folder."""
    root: Path
    database: Path
    env_file: Path | None
    knowledge: Path
    failed_ingest: Path

    @classmethod
    def from_settings(cls) -> "Sources":
        from sqlalchemy.engine import make_url

        from backend.config import Settings, settings
        from backend.services.system_status import FAILED_INGEST_DIR

        url = make_url(settings.database_url)
        if url.get_backend_name() != "sqlite" or url.database in (None, "", ":memory:"):
            raise ArchiveError("Backups need the database in a local SQLite file (DATABASE_URL).")
        env_file = Settings.model_config.get("env_file")  # the file the app read its settings from, if any
        return cls(root=PROJECT_DIR, database=Path(url.database).absolute(),
                   env_file=Path(env_file).absolute() if env_file else None,
                   knowledge=Path(settings.knowledge_dir).absolute(), failed_ingest=FAILED_INGEST_DIR)


def key_fingerprint(key: str) -> str:
    """Tells keys apart without revealing them: the first 16 hex characters of the key's sha256."""
    return hashlib.sha256(key.strip().encode()).hexdigest()[:16]


def recipient(text: str) -> x25519.Recipient:
    try:
        return x25519.Recipient.from_str(text.strip())
    except pyrage.RecipientError:
        raise ArchiveError("BACKUP_AGE_RECIPIENT isn't an age public key (one starts with age1).") from None


# ------------------------------------------------------------------ building


def _private_file(path: Path):
    """A new file only this user can read (never following a link left in its place)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    return os.fdopen(fd, "wb")


def _copy_hashed(reader, dest: Path) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256()
    with _private_file(dest) as out:
        while chunk := reader.read(CHUNK):
            sha.update(chunk)
            out.write(chunk)
    return sha.hexdigest()


def _snapshot_database(source: Path, dest: Path) -> str:
    if not source.is_file():
        raise ArchiveError(f"The database file {source} doesn't exist.")
    try:
        src = sqlite3.connect(source, timeout=30)
        try:
            dst = sqlite3.connect(dest)
            try:
                src.backup(dst)  # all pages in one step: one read transaction, so one consistent moment
                dst.execute("PRAGMA journal_mode=DELETE")  # the copy is WAL like its source; make it one file
                check = dst.execute("PRAGMA integrity_check").fetchall()
            finally:
                dst.close()
        finally:
            src.close()
    except sqlite3.Error as exc:
        raise ArchiveError(f"Couldn't copy the database ({type(exc).__name__}: {exc}).") from exc
    if check != [("ok",)]:
        raise ArchiveError("The database copy failed its integrity check, so the live database may be damaged.")
    os.chmod(dest, 0o600)
    with open(dest, "rb") as reader:
        return hashlib.file_digest(reader, "sha256").hexdigest()


def _files_under(folder: Path) -> Iterator[Path]:
    """Regular files under `folder`, in a stable order. Links are skipped, never followed out of the folder."""
    if not folder.is_dir():
        return
    for top, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(top, d)))
        for name in sorted(files):
            path = Path(top, name)
            if path.is_file() and not path.is_symlink():
                yield path


def _recorded(path: Path, root: Path) -> str:
    """Where a part lived: relative to the Keevah folder when inside it, otherwise the absolute path."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(resolved)


def _plain(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mode = 0o600
    return info


def build(staging: Path, sources: Sources | None = None) -> Path:
    """Build the plain archive in `staging` (a private folder the caller removes) and return its path."""
    from backend.config import settings
    from backend.database import utcnow
    from backend.services.system_status import app_version

    sources = sources or Sources.from_settings()
    content = staging / "content"
    content.mkdir(mode=0o700)
    files = {MEMBERS["database"]: _snapshot_database(sources.database, content / MEMBERS["database"])}
    env_file = sources.env_file if sources.env_file is not None and sources.env_file.is_file() else None
    if env_file is not None:
        with open(env_file, "rb") as reader:
            files[MEMBERS["env"]] = _copy_hashed(reader, content / MEMBERS["env"])
    for part in FOLDERS:
        folder = getattr(sources, part)
        for path in _files_under(folder):
            name = f"{MEMBERS[part]}/{path.relative_to(folder).as_posix()}"
            with open(path, "rb") as reader:
                files[name] = _copy_hashed(reader, content / name)

    manifest = {
        "version": MANIFEST_VERSION,
        "created_at": utcnow().isoformat(timespec="seconds"),
        "app_version": app_version(),
        "db_key_fingerprint": key_fingerprint(settings.db_encrypt_key),
        "paths": {
            "database": _recorded(sources.database, sources.root),
            "env": _recorded(env_file, sources.root) if env_file is not None else None,
            "knowledge": _recorded(sources.knowledge, sources.root),
            "failed_ingest": _recorded(sources.failed_ingest, sources.root),
        },
        "files": files,
    }
    out = staging / "backup.tar.gz"
    body = json.dumps(manifest, indent=2, sort_keys=True).encode()
    with _private_file(out) as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
        info = _plain(tarfile.TarInfo(MANIFEST))
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
        for name in sorted(files):
            tar.add(content / name, arcname=name, recursive=False, filter=_plain)
    shutil.rmtree(content)  # the plain copies have served their purpose
    return out


def env_holds_key(env_file: Path | None, key: str) -> bool:
    """Whether a .env file sets DB_ENCRYPT_KEY to `key` (if not, the backup alone can't open encrypted fields)."""
    if env_file is None or not env_file.is_file():
        return False
    from dotenv import dotenv_values

    found = dotenv_values(env_file).get("DB_ENCRYPT_KEY")
    return bool(found) and key_fingerprint(found) == key_fingerprint(key)


def encrypt(path: Path, recipient_text: str) -> Path:
    """Encrypt `path` to the age public key, streaming, into `<path>.age` beside it (mode 600)."""
    to = recipient(recipient_text)
    out = path.with_name(path.name + ".age")
    try:
        with open(path, "rb") as reader, _private_file(out) as writer:
            pyrage.encrypt_io(reader, writer, [to])
    except pyrage.EncryptError as exc:
        out.unlink(missing_ok=True)
        raise ArchiveError(f"Couldn't encrypt the backup ({exc}).") from None
    return out


# ------------------------------------------------------------------ reading one back (restores)


def _allowed(name: str) -> bool:
    path = PurePosixPath(name)
    if "\\" in name or path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        return False
    if name in (MANIFEST, MEMBERS["database"], MEMBERS["env"]):
        return True
    return len(path.parts) > 1 and path.parts[0] in (MEMBERS[p] for p in FOLDERS)


def _manifest(raw: bytes) -> dict:
    try:
        manifest = json.loads(raw)
    except ValueError:
        raise ArchiveError("The backup's manifest can't be read.") from None
    if not isinstance(manifest, dict) or manifest.get("version") != MANIFEST_VERSION:
        version = manifest.get("version") if isinstance(manifest, dict) else None
        raise ArchiveError(f"This backup's format (version {version!r}) isn't one this restore understands.")
    files, paths = manifest.get("files"), manifest.get("paths")
    if (not isinstance(files, dict) or not isinstance(paths, dict)
            or not all(isinstance(k, str) and isinstance(v, str) and len(v) == 64 for k, v in files.items())
            or not all(part in MEMBERS and (v is None or isinstance(v, str)) for part, v in paths.items())):
        raise ArchiveError("The backup's manifest is incomplete.")
    if MEMBERS["database"] not in files:
        raise ArchiveError("The backup holds no database.")
    return manifest


def _open_tar(archive: Path) -> tarfile.TarFile:
    try:
        return tarfile.open(archive, "r:gz")
    except (tarfile.TarError, OSError, EOFError):
        raise ArchiveError("This isn't a readable Keevah backup (not a gzipped tar file).") from None


def read_verified(archive: Path, dest: Path) -> dict:
    """Unpack a decrypted archive into `dest` (made with mode 700) and return its manifest, checking as it goes:
    only plain files with the names a backup uses (no links, no paths that climb out), exactly the files the
    manifest lists, each matching its sha256. Raises ArchiveError at the first problem; `dest` is then the caller's
    to remove."""
    with _open_tar(archive) as tar:
        try:
            members = tar.getmembers()
        except DAMAGED:
            raise ArchiveError("The backup file is damaged (it can't be read to the end).") from None
        entries: dict[str, tarfile.TarInfo] = {}
        for member in members:
            if member.isdir():
                continue
            if not member.isreg() or not _allowed(member.name):
                raise ArchiveError(f"The backup holds something a backup never does: {member.name!r}.")
            if member.name in entries:
                raise ArchiveError(f"The backup holds {member.name} twice.")
            entries[member.name] = member
        if MANIFEST not in entries:
            raise ArchiveError("The backup has no manifest.")
        manifest = _manifest(tar.extractfile(entries.pop(MANIFEST)).read())
        expected = manifest["files"]
        if missing := sorted(set(expected) - set(entries)):
            raise ArchiveError(f"The backup is missing {missing[0]} (and {len(missing) - 1} more)."
                               if len(missing) > 1 else f"The backup is missing {missing[0]}.")
        if extra := sorted(set(entries) - set(expected)):
            raise ArchiveError(f"The backup holds {extra[0]}, which its manifest doesn't list.")

        dest.mkdir(mode=0o700, parents=True, exist_ok=True)
        with _private_file(dest / MANIFEST) as out:
            out.write(json.dumps(manifest, indent=2, sort_keys=True).encode())
        for name in sorted(entries):
            try:
                found = _copy_hashed(tar.extractfile(entries[name]), dest / name)
            except DAMAGED:  # anything else (a full disk) is raised as it is
                raise ArchiveError(f"{name} can't be read from the backup: the file is damaged.") from None
            if found != expected[name]:
                raise ArchiveError(f"{name} doesn't match its checksum: the backup is damaged or was changed.")
    return manifest
