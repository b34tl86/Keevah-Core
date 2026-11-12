"""Where backup archives are kept: a folder (or a NAS mounted on one), an SMB share, or an S3-compatible bucket.

A target only ever touches archives named like its own (`keevah-backup-<UTC time>.tar.gz.age`, or
`keevah-org-<organisation>-<UTC time>.tar.gz.age` for a backup of one organisation): it lists and deletes nothing
else, so pruning can never remove someone else's file that happens to share the folder. The one
exception is the probe file Test connection writes and removes at once (`.keevah-probe-<random>`).

Every target raises `LocationUnreachable` when it can't reach its location, so the outage alerts can say so.
"""
from __future__ import annotations

import errno
import logging
import os
import re
import secrets
import shutil
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from backend.services.backup import BackupError

log = logging.getLogger(__name__)

# keevah-backup-*.tar.gz.age, with the * a UTC time; keevah-org-<subdomain>-*.tar.gz.age for a backup of one
# organisation. Nothing else is ever ours.
NAME_PATTERN = re.compile(r"keevah-(?:backup|org-(?P<org>[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))-"
                          r"(?P<at>\d{8}T\d{6})Z\.tar\.gz\.age")
PART_PATTERN = re.compile(NAME_PATTERN.pattern + r"\.part")  # one being written (put)
COPY_CHUNK = 1024 * 1024
PROBE_BODY = b"Keevah checks it can write here. This file is removed straight away.\n"
NETWORK_TIMEOUT = 15  # seconds, for SMB and S3 connections
# Where Linux lists the mount points it should have, and those it has now. Missing on Windows and macOS: then no
# folder is taken for a NAS mount point.
FSTAB = Path("/etc/fstab")
MOUNTS = Path("/proc/mounts")
NAS_NOT_MOUNTED = "This looks like a NAS mount point that isn't mounted. Mount the NAS, then test again."


class LocationUnreachable(BackupError):
    """The location can't be reached or used (missing folder, wrong password, no network).

    `code` names a folder's case for the dashboard, each with its own next step: folder_missing (Keevah may create
    it when `can_create`), parent_missing, parent_not_writable, not_allowed, nas_not_mounted, not_a_folder,
    not_writable, invalid_path. None for shares and buckets."""

    def __init__(self, message: str, code: str | None = None, can_create: bool = False):
        super().__init__(message)
        self.code, self.can_create = code, can_create


class LocationFull(BackupError):
    """The location hasn't room for a backup."""


def archive_name(at: datetime) -> str:
    """The archive's name for a run at `at` (naive UTC)."""
    return f"keevah-backup-{at:%Y%m%dT%H%M%S}Z.tar.gz.age"


def org_archive_name(slug: str, at: datetime) -> str:
    """The archive's name for a backup of one organisation (`slug`: its subdomain) at `at` (naive UTC)."""
    return f"keevah-org-{slug}-{at:%Y%m%dT%H%M%S}Z.tar.gz.age"


def archive_time(name: str) -> datetime | None:
    """When an archive was made (naive UTC), read from its name."""
    match = NAME_PATTERN.fullmatch(name)
    return datetime.strptime(match.group("at"), "%Y%m%dT%H%M%S") if match else None


def archive_org(name: str) -> str | None:
    """The organisation (its subdomain) a backup of one organisation is of; None for a whole-server backup."""
    match = NAME_PATTERN.fullmatch(name)
    return match.group("org") if match else None


def is_archive_name(name: str) -> bool:
    return bool(NAME_PATTERN.fullmatch(name or ""))


def _oldest_first(entry: Entry):
    return archive_time(entry.name) or datetime.min, entry.name


def _own(name: str) -> str:
    if not NAME_PATTERN.fullmatch(name):
        raise ValueError(f"Not a Keevah backup archive name: {name!r}")
    return name


def _probe_name() -> str:
    return f".keevah-probe-{secrets.token_hex(6)}"


def _service_user() -> str:
    """The account Keevah runs as ("keevah" on a server set up by install.sh), for the fix in a folder message."""
    try:
        import pwd  # not on Windows
        return pwd.getpwuid(os.geteuid()).pw_name
    except (ImportError, AttributeError, KeyError):
        return "keevah"


@dataclass(frozen=True)
class Entry:
    name: str
    size: int | None


class BackupTarget(Protocol):
    def put(self, name: str, source: Path) -> None: ...

    def list(self) -> list[str]: ...

    def get(self, name: str, dest: Path) -> None: ...

    def delete(self, name: str) -> None: ...


def describe(target) -> str:
    """Where a target is, in words for messages ("the backup folder /srv/backups")."""
    return getattr(target, "label", None) or "the backup location"


class FolderTarget:
    """Archives in one folder. The folder must already exist: a NAS that isn't mounted is an error, never a folder
    quietly made on the local disk. Each archive is written as `<name>.part` (mode 600), flushed to disk, then
    renamed, so a folder never holds half an archive under a real name."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.label = f"the backup folder {self.root}"

    def _fix(self) -> str:
        user = _service_user()
        return f"sudo chown {user}:{user} {self.root} && sudo chmod 700 {self.root}"

    def _folder(self) -> Path:
        try:
            info = self.root.stat()
        except PermissionError:
            raise self._not_allowed() from None
        except (FileNotFoundError, NotADirectoryError):
            raise self._missing() from None
        except OSError as exc:
            raise LocationUnreachable(f"Keevah can't open the backup folder {self.root}: "
                                      f"{exc.strerror or type(exc).__name__}") from None
        if not stat.S_ISDIR(info.st_mode):
            raise LocationUnreachable(f"{self.root} is a file, not a folder. Choose a folder.", code="not_a_folder")
        if unmounted_mount_point(self.root) is not None:  # an empty mount point: writing here fills the local disk
            raise LocationUnreachable(f"{NAS_NOT_MOUNTED} ({self.root})", code="nas_not_mounted")
        if not os.access(self.root, os.W_OK | os.X_OK):
            raise LocationUnreachable(f"Keevah can't write to the backup folder {self.root}: it runs as the user "
                                      f"{_service_user()}, who doesn't own it. Give it to Keevah: {self._fix()}",
                                      code="not_writable")
        if self.open_to_others():
            log.warning("Backups: the backup folder %s is open to other users; set it to 700", self.root)
        return self.root

    def _not_allowed(self) -> LocationUnreachable:
        # Usually a folder inside someone's home folder: Ubuntu makes /home/<name> private to that person.
        user = _service_user()
        return LocationUnreachable(
            f"Keevah isn't allowed into {self.root}: it runs as the user {user}, and a folder it sits in is "
            f"closed to that user. Folders in someone's home folder are private to them. Use a folder such as "
            f"/var/backups/keevah instead: sudo mkdir -p /var/backups/keevah && sudo chown {user}:{user} "
            f"/var/backups/keevah && sudo chmod 700 /var/backups/keevah", code="not_allowed")

    def _missing(self) -> LocationUnreachable:
        """Why a folder that isn't there can't be used, and whether Keevah may create it: only the last part of
        the path, in a folder it can write to, and never where a NAS should be mounted."""
        if unmounted_mount_point(self.root) is not None:
            return LocationUnreachable(f"{NAS_NOT_MOUNTED} ({self.root})", code="nas_not_mounted")
        parent = self.root.parent
        by_hand = f"sudo mkdir {self.root} && {self._fix()}"
        try:
            parent_info = parent.stat()
        except PermissionError:
            return self._not_allowed()
        except OSError:
            return LocationUnreachable(f"Neither the backup folder {self.root} nor the folder it would be in "
                                       f"({parent}) exists. Check the path, or create them by hand: "
                                       f"sudo mkdir -p {self.root} && {self._fix()}", code="parent_missing")
        if not stat.S_ISDIR(parent_info.st_mode):
            return LocationUnreachable(f"{parent} is a file, not a folder. Check the path.", code="parent_missing")
        if not os.access(parent, os.W_OK | os.X_OK):
            return LocationUnreachable(f"The backup folder {self.root} doesn't exist, and Keevah can't create it "
                                       f"in {parent}. Create it by hand: {by_hand}", code="parent_not_writable")
        return LocationUnreachable(f"The backup folder {self.root} doesn't exist. Keevah can create it for you "
                                   f"(Create folder), or create it by hand: {by_hand}. If a NAS should be mounted "
                                   f"there, mount it instead.", code="folder_missing", can_create=True)

    def open_to_others(self) -> bool:
        """Whether other users on the server can look in the folder (its mode is wider than 700)."""
        if os.name == "nt":  # Windows has no such mode bits
            return False
        try:
            return bool(stat.S_IMODE(self.root.stat().st_mode) & 0o077)
        except OSError:
            return False

    def create(self) -> bool:
        """Create the missing folder, mode 700, owned by the user Keevah runs as: only the last part of the path,
        and only when _missing() allows it. False when it was already there and fine."""
        if not self.root.is_absolute() or ".." in self.root.parts:
            raise LocationUnreachable("Enter the folder's full path, without .. in it.", code="invalid_path")
        try:
            self._folder()
            return False
        except LocationUnreachable as exc:
            if not exc.can_create:
                raise
        try:
            os.mkdir(self.root, 0o700)  # the umask can only narrow this; chmod makes it exact
            os.chmod(self.root, 0o700)
        except FileExistsError:
            self._folder()  # made a moment ago (another click): fine if it can be used
            return False
        except OSError as exc:
            raise LocationUnreachable(f"Keevah couldn't create {self.root}: {exc.strerror or type(exc).__name__}",
                                      code="parent_not_writable") from exc
        log.info("Backups: created the backup folder %s", self.root)
        return True

    def free_bytes(self) -> int | None:
        """Space left where archives are written (a missing folder is LocationUnreachable). None when the mount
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
            kind = LocationFull if exc.errno == errno.ENOSPC else BackupError
            raise kind(f"Couldn't write to the backup folder {folder}: {exc.strerror or type(exc).__name__}"
                       ) from exc
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        _sync_folder(folder)

    def list(self) -> list[str]:
        """This folder's archives, oldest first. Only regular files with our name: never a .part, a link or a
        folder that happens to look like one."""
        return [entry.name for entry in self.entries()]

    def entries(self) -> list[Entry]:
        if not self.root.is_dir():
            return []
        found = []
        for entry in os.scandir(self.root):
            if NAME_PATTERN.fullmatch(entry.name) and entry.is_file(follow_symlinks=False):
                found.append(Entry(entry.name, entry.stat(follow_symlinks=False).st_size))
        return sorted(found, key=_oldest_first)

    def get(self, name: str, dest: Path) -> None:
        shutil.copyfile(self._folder() / _own(name), dest)

    def local_path(self, name: str) -> Path | None:
        """The archive itself, to send as it is (a download); None when it isn't there."""
        path = self._folder() / _own(name)
        return path if path.is_file() and not path.is_symlink() else None

    def delete(self, name: str) -> None:
        path = self.root / _own(name)
        if path.is_file() and not path.is_symlink():
            path.unlink()

    def probe(self) -> int | None:
        """Write and remove a small file; the free bytes (None: not reported)."""
        folder = self._folder()
        path = folder / _probe_name()
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "wb") as out:
                out.write(PROBE_BODY)
            path.unlink()
        except OSError as exc:
            path.unlink(missing_ok=True)
            raise LocationUnreachable(f"Keevah can't write to {folder}: {exc.strerror or type(exc).__name__}. "
                                      "The service user needs write access.") from exc
        return self.free_bytes()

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


def _unescape(field: str) -> str:
    """fstab and /proc/mounts write a space in a path as \\040 (and a tab as \\011)."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def _mount_points(path: Path) -> set[str]:
    """The mount points (second field) in an fstab-style file; none when there's no such file."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    found = set()
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 2 and not fields[0].startswith("#") and fields[1].startswith("/"):
            found.add(os.path.normpath(_unescape(fields[1])))
    return found


def unmounted_mount_point(folder: Path, fstab: Path | None = None, mounts: Path | None = None) -> str | None:
    """The folder, or a folder it's in, that /etc/fstab says should have something mounted on it but hasn't now
    (a NAS that isn't mounted); None otherwise, and always on a system without /etc/fstab."""
    listed = _mount_points(fstab or FSTAB) - {"/"}
    if not listed:
        return None
    mounted = _mount_points(mounts or MOUNTS)
    here = Path(os.path.normpath(str(folder)))
    for candidate in (here, *here.parents):
        point = str(candidate)
        if point in listed and point not in mounted and not os.path.ismount(point):
            return point
    return None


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


# ------------------------------------------------------------------ SMB share (smbprotocol, in-app)


class SmbTarget:
    """Archives in a folder on an SMB share (Windows, a NAS, Samba), reached by Keevah itself: nothing is mounted.
    Written as `<name>.part`, then renamed, as in a folder. `client` is the smbclient module (a fake in tests)."""

    def __init__(self, server: str, share: str, folder: str = "", username: str = "", password: str = "",
                 port: int = 445, client=None):
        self.server, self.share, self.port = server, share, port
        self.folder = folder.strip("/\\")
        self.username, self.password = username, password
        self._client = client
        shown = "\\".join(p for p in (f"\\\\{server}", share, self.folder.replace("/", "\\")) if p)
        self.label = f"the share {shown}"

    @property
    def client(self):
        if self._client is None:
            import smbclient  # loaded only when a share is used

            self._client = smbclient
        return self._client

    def _kwargs(self) -> dict:
        return {"username": self.username or None, "password": self.password or None, "port": self.port,
                "connection_timeout": NETWORK_TIMEOUT}

    def _path(self, name: str = "") -> str:
        parts = [f"\\\\{self.server}", self.share, *(p for p in self.folder.split("/") if p)]
        if name:
            parts.append(name)
        return "\\".join(parts)

    def _unreachable(self, exc: Exception, doing: str) -> LocationUnreachable:
        reason = str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__
        return LocationUnreachable(f"Couldn't {doing} {self.label}: {reason}")

    def _ensure_folder(self) -> None:
        try:
            self.client.makedirs(self._path(), exist_ok=True, **self._kwargs())
        except Exception as exc:
            raise self._unreachable(exc, "open") from exc

    def free_bytes(self) -> int | None:
        try:
            volume = self.client.stat_volume(self._path(), **self._kwargs())
        except Exception as exc:
            raise self._unreachable(exc, "read the free space on") from exc
        return volume.caller_available_size if volume.total_size else None

    def put(self, name: str, source: Path) -> None:
        self._ensure_folder()
        part, final = self._path(f"{_own(name)}.part"), self._path(name)
        try:
            with open(source, "rb") as src, self.client.open_file(part, mode="wb", **self._kwargs()) as out:
                shutil.copyfileobj(src, out, COPY_CHUNK)
            self.client.replace(part, final, **self._kwargs())
        except Exception as exc:
            try:
                self.client.remove(part, **self._kwargs())
            except Exception:
                pass
            raise self._unreachable(exc, "write to") from exc

    def entries(self) -> list[Entry]:
        try:
            found = [(entry.name, entry) for entry in self.client.scandir(self._path(), **self._kwargs())]
        except FileNotFoundError:
            return []
        except Exception as exc:
            raise self._unreachable(exc, "list") from exc
        out = []
        for name, entry in found:
            if NAME_PATTERN.fullmatch(name) and entry.is_file():
                try:
                    size = entry.stat().st_size
                except Exception:
                    size = None
                out.append(Entry(name, size))
        return sorted(out, key=_oldest_first)

    def list(self) -> list[str]:
        return [e.name for e in self.entries()]

    def get(self, name: str, dest: Path) -> None:
        try:
            with self.client.open_file(self._path(_own(name)), mode="rb", **self._kwargs()) as src, \
                    open(dest, "wb") as out:
                shutil.copyfileobj(src, out, COPY_CHUNK)
        except Exception as exc:
            raise self._unreachable(exc, "read from") from exc

    def delete(self, name: str) -> None:
        try:
            self.client.remove(self._path(_own(name)), **self._kwargs())
        except FileNotFoundError:
            pass
        except Exception as exc:
            raise self._unreachable(exc, "remove an old backup from") from exc

    def probe(self) -> int | None:
        self._ensure_folder()
        path = self._path(_probe_name())
        try:
            with self.client.open_file(path, mode="wb", **self._kwargs()) as out:
                out.write(PROBE_BODY)
            self.client.remove(path, **self._kwargs())
        except Exception as exc:
            raise self._unreachable(exc, "write to") from exc
        return self.free_bytes()


# ------------------------------------------------------------------ S3-compatible bucket (boto3)


class S3Target:
    """Archives in a bucket on AWS S3 or anything that speaks S3 (Wasabi, MinIO, Backblaze B2, …), under an
    optional folder (prefix). Uploads are whole objects (boto3 splits large ones into parts), so a bucket never
    shows half an archive. A bucket has no free space to report."""

    def __init__(self, bucket: str, prefix: str = "", access_key_id: str = "", secret_access_key: str = "",
                 endpoint: str = "", region: str = "", client=None):
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.access_key_id, self.secret_access_key = access_key_id, secret_access_key
        self.endpoint, self.region = endpoint.strip(), region.strip()
        self._client = client
        where = f"{bucket}/{self.prefix}" if self.prefix else bucket
        self.label = f"the bucket {where}" + (f" at {self.endpoint}" if self.endpoint else "")

    @property
    def client(self):
        if self._client is None:
            import boto3  # loaded only when a bucket is used
            from botocore.config import Config

            self._client = boto3.client(
                "s3", endpoint_url=self.endpoint or None, region_name=self.region or None,
                aws_access_key_id=self.access_key_id or None, aws_secret_access_key=self.secret_access_key or None,
                config=Config(connect_timeout=NETWORK_TIMEOUT, read_timeout=60, retries={"max_attempts": 3}))
        return self._client

    def _key(self, name: str) -> str:
        return f"{self.prefix}/{name}" if self.prefix else name

    def _unreachable(self, exc: Exception, doing: str) -> LocationUnreachable:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code") if hasattr(exc, "response") else None
        reason = {"NoSuchBucket": "the bucket doesn't exist", "AccessDenied": "access denied (check the keys and "
                  "the bucket's permissions)", "InvalidAccessKeyId": "the access key isn't known",
                  "SignatureDoesNotMatch": "the secret key is wrong"}.get(code or "")
        if reason is None:
            text = str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__
            reason = text
        return LocationUnreachable(f"Couldn't {doing} {self.label}: {reason}")

    def free_bytes(self) -> int | None:
        return None

    def put(self, name: str, source: Path) -> None:
        try:
            self.client.upload_file(str(source), self.bucket, self._key(_own(name)))
        except Exception as exc:
            raise self._unreachable(exc, "upload to") from exc

    def entries(self) -> list[Entry]:
        found = []
        start = f"{self.prefix}/" if self.prefix else ""
        try:
            for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=start,
                                                                              Delimiter="/"):
                for item in page.get("Contents", []):
                    name = item["Key"][len(start):]
                    if NAME_PATTERN.fullmatch(name):
                        found.append(Entry(name, item.get("Size")))
        except Exception as exc:
            raise self._unreachable(exc, "list") from exc
        return sorted(found, key=_oldest_first)

    def list(self) -> list[str]:
        return [e.name for e in self.entries()]

    def get(self, name: str, dest: Path) -> None:
        try:
            self.client.download_file(self.bucket, self._key(_own(name)), str(dest))
        except Exception as exc:
            raise self._unreachable(exc, "download from") from exc

    def delete(self, name: str) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=self._key(_own(name)))
        except Exception as exc:
            raise self._unreachable(exc, "remove an old backup from") from exc

    def probe(self) -> int | None:
        key = self._key(_probe_name())
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=PROBE_BODY)
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            raise self._unreachable(exc, "write to") from exc
        return None
