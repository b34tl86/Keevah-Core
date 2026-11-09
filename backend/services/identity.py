"""This server's identity: a random server id, made on first start and kept in the identity folder.

The identity folder (`data/identity/`, or `identity/` in the packaged app's data folder) is never put in a backup
and a restore never writes into it. So a backup restored on another machine can tell it's somewhere new, and a
future licence kept beside the id (`identity/licence`) can't travel with a backup.

Nothing here reads Keevah's settings at import time: the restore script uses `folder_for` on a machine with no
settings yet.
"""
import os
import re
import secrets
from pathlib import Path

ID_FILE = "server_id"
LICENCE_FILE = "licence"
ID_PATTERN = re.compile(r"srv_[0-9a-f]{24}")
PACKAGED_ENV = "keevah.env"  # the packaged app's settings file, in its data folder


def data_home_for(root: Path) -> Path:
    """The folder Keevah keeps its data in, for a Keevah folder (or packaged data folder) `root`."""
    return root if (root / PACKAGED_ENV).is_file() else root / "data"


def folder_for(root: Path) -> Path:
    return data_home_for(root) / "identity"


def data_home() -> Path:
    """The running app's data folder: the packaged app's (beside keevah.env), else <Keevah folder>/data."""
    from backend.config import PROJECT_DIR, Settings

    env_file = Settings.model_config.get("env_file")
    if env_file and Path(env_file).name == PACKAGED_ENV:
        return Path(env_file).absolute().parent
    return PROJECT_DIR / "data"


def folder() -> Path:
    return data_home() / "identity"


def read_id(identity_folder: Path) -> str | None:
    """The server id stored in `identity_folder`, or None (none yet, or not one of ours)."""
    try:
        text = (identity_folder / ID_FILE).read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if ID_PATTERN.fullmatch(text) else None


def ensure_id(identity_folder: Path) -> str:
    """The server id, made (mode 600, in a folder of mode 700) when there's none yet."""
    found = read_id(identity_folder)
    if found:
        return found
    identity_folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    new = f"srv_{secrets.token_hex(12)}"
    path = identity_folder / ID_FILE
    temp = identity_folder / f".{ID_FILE}.{secrets.token_hex(4)}"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as out:
        out.write(new + "\n")
    try:
        os.link(temp, path)  # never replaces an id another process made at the same moment
    except FileExistsError:
        pass
    except OSError:
        if not path.exists():
            os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return read_id(identity_folder) or new


_cached: str | None = None


def server_id() -> str:
    """This server's id (made on first use)."""
    global _cached
    if _cached is None:
        _cached = ensure_id(folder())
    return _cached
