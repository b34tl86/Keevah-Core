"""Where backup archives are kept. A folder (or a NAS mounted on one) now; an S3-compatible bucket can follow.

A target only ever touches archives named like its own (`keevah-backup-<UTC time>.tar.gz.age`): it lists and
deletes nothing else, so pruning can never remove someone else's file that happens to share the folder.
"""
import logging
import os
import re
import shutil
import stat
from datetime import datetime
from pathlib import Path
from typing import Protocol

from backend.services.backup import BackupError

log = logging.getLogger(__name__)

# keevah-backup-*.tar.gz.age, with the * a UTC time (so names sort oldest first). Nothing else is ever ours.
NAME_PATTERN = re.compile(r"keevah-backup-\d{8}T\d{6}Z\.tar\.gz\.age")
PART_PATTERN = re.compile(NAME_PATTERN.pattern + r"\.part")  # one being written (put)
COPY_CHUNK = 1024 * 1024


def archive_name(at: datetime) -> str:
    """The archive's name for a run at `at` (naive UTC)."""
    return f"keevah-backup-{at:%Y%m%dT%H%M%S}Z.tar.gz.age"


def _own(name: str) -> str:
    if not NAME_PATTERN.fullmatch(name):
        raise ValueError(f"Not a Keevah backup archive name: {name!r}")
    return name


class BackupTarget(Protocol):
    def put(self, name: str, source: Path) -> None: ...

    def list(self) -> list[str]: ...

    def get(self, name: str, dest: Path) -> None: ...

    def delete(self, name: str) -> None: ...


class FolderTarget:
    """Archives in one folder. The folder must already exist: a NAS that isn't mounted is an error, never a folder
    quietly made on the local disk. Each archive is written as `<name>.part` (mode 600), flushed to disk, then
    renamed, so a folder never holds half an archive under a real name."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _folder(self) -> Path:
        if not self.root.is_dir():
            raise BackupError(f"The backup folder {self.root} doesn't exist. Create it (owned by the service user, "
                              "mode 700) or mount the NAS there.")
        mode = stat.S_IMODE(self.root.stat().st_mode)
        if mode & 0o077:
            log.warning("Backups: the backup folder %s is open to other users (mode %o); set it to 700",
                        self.root, mode)
        return self.root

    def free_bytes(self) -> int | None:
        """Space left where archives are written (a missing folder is the usual BackupError). None when the mount
        doesn't say (some network and FUSE mounts report a total of 0)."""
        usage = shutil.disk_usage(self._folder())
        return usage.free if usage.total else None

    def put(self, name: str, source: Path) -> None:
        folder = self._folder()
        final = folder / _own(name)
        part = folder / f"{name}.part"
        try:
            part.unlink(missing_ok=True)  # left by a run that was killed half way
            fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "wb") as out, open(source, "rb") as src:
                shutil.copyfileobj(src, out, COPY_CHUNK)
                out.flush()
                os.fsync(out.fileno())
            os.replace(part, final)
        except OSError as exc:
            part.unlink(missing_ok=True)
            raise BackupError(f"Couldn't write to the backup folder {folder}: {exc.strerror or type(exc).__name__}"
                              ) from exc
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        _sync_folder(folder)

    def list(self) -> list[str]:
        """This folder's archives, oldest first. Only regular files with our name: never a .part, a link or a
        folder that happens to look like one."""
        if not self.root.is_dir():
            return []
        return sorted(entry.name for entry in os.scandir(self.root)
                      if NAME_PATTERN.fullmatch(entry.name) and entry.is_file(follow_symlinks=False))

    def get(self, name: str, dest: Path) -> None:
        shutil.copyfile(self._folder() / _own(name), dest)

    def delete(self, name: str) -> None:
        path = self.root / _own(name)
        if path.is_file() and not path.is_symlink():
            path.unlink()

    def remove_stale_parts(self, before: float) -> None:
        """Half-written archives (`<name>.part`, ours only) that a run killed half way left behind: removed when
        not written to since `before` (a time.time()). One still being written keeps changing."""
        if not self.root.is_dir():
            return
        for entry in os.scandir(self.root):
            try:
                if (PART_PATTERN.fullmatch(entry.name) and entry.is_file(follow_symlinks=False)
                        and entry.stat(follow_symlinks=False).st_mtime < before):
                    os.unlink(entry.path)
                    log.warning("Backups: removed %s, left by a run that stopped half way", entry.name)
            except OSError as exc:
                log.warning("Backups: couldn't remove %s (%s)", entry.name, exc.strerror or type(exc).__name__)


def _sync_folder(folder: Path) -> None:
    """Make the rename itself survive a power cut (best effort: not every file system allows it)."""
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
