"""Restore a Keevah backup: check it, unpack it to <root>/restore-staging/, and with --apply swap it in.

From the Keevah folder:
    python -m scripts.restore_backup keevah-backup-….tar.gz.age            check and stage (asks for the key)
    python -m scripts.restore_backup keevah-backup-….tar.gz.age --apply    ... then swap the files in
    python -m scripts.restore_backup backup.tar.gz --decrypted [--apply]   decrypted elsewhere (age -d)
    --root DIR    the Keevah folder to restore into (default: the current folder)

The private key (the line starting AGE-SECRET-KEY-1) is read from standard input: pasted at a hidden prompt, or
piped in (`… < /media/usb/keevah-backup.key`, or from a password manager's command line). It is held in memory
only, for the decryption, and never written anywhere: not to the staging folder, a temporary file or the output.
Or decrypt the archive on another machine and pass the decrypted file with --decrypted: then no key is asked for.

Nothing is changed until the whole archive has been checked: the manifest, every file's sha256 and the database's
integrity. --apply refuses while the backend still answers on BACKEND_URL (stop the backend and the telephony
service first). Every file it replaces is kept beside the new one as <name>.before-restore-<time>; it only ever
writes inside --root. It doesn't read Keevah's settings, so it works on a new machine before a .env exists.

Where each part goes back to comes from the manifest, which nothing signs, so it's checked too, and printed before
anything moves: the database must be a .db file, the file DATABASE_URL names (in this folder's .env or the
backup's) or an existing SQLite database, and the settings a file named .env; the knowledge files and unsaved
call records are folders; none may be --root itself, sit inside another part, or sit inside Keevah's own code
(backend/, frontend/, telephony/, scripts/, .git/, .venv/) or the staging folder. Otherwise nothing is swapped in:
every part stays in restore-staging, to be copied by hand.
"""
import argparse
import getpass
import os
import shutil
import socket
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

if __package__ in (None, ""):  # run as a file (python scripts/restore_backup.py): find the backend package
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pyrage
from pyrage import x25519

from backend.services.backup.archive import (
    FOLDERS,
    MEMBERS,
    ArchiveError,
    key_fingerprint,
    read_verified,
)

STAGING = "restore-staging"
DEFAULT_BACKEND_URL = "http://127.0.0.1:8000"
KEY_PREFIX = "AGE-SECRET-KEY-1"
LABELS = {"database": "database", "env": ".env", "knowledge": "knowledge files", "failed_ingest": "unsaved call records"}
# A backup never puts anything here (compared without case: a Mac's disk doesn't tell Backend/ from backend/).
NEVER_UNDER = ("backend", "frontend", "telephony", "scripts", ".git", ".venv", STAGING)


class RestoreError(Exception):
    """Stops the restore with a plain reason. keep_staging: the checked files stay in restore-staging."""

    def __init__(self, message: str, keep_staging: bool = False):
        super().__init__(message)
        self.keep_staging = keep_staging


def _identities(stdin) -> list:
    """The private key(s) from standard input, as pyrage identities. The text is never echoed, logged or saved."""
    if stdin.isatty():
        text = getpass.getpass(f"Backup private key ({KEY_PREFIX}…, not shown): ")
    else:
        text = stdin.read()
    lines = [line.strip() for line in text.splitlines() if line.strip().upper().startswith(KEY_PREFIX)]
    if not lines:
        raise RestoreError(f"No private key was given: paste the line that starts with {KEY_PREFIX}.")
    try:
        return [x25519.Identity.from_str(line) for line in lines]
    except pyrage.IdentityError:
        raise RestoreError("That isn't a valid age private key.") from None


def _decrypt(archive: Path, dest: Path, identities: list) -> None:
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with open(archive, "rb") as reader, os.fdopen(fd, "wb") as writer:
        try:
            pyrage.decrypt_io(reader, writer, identities)
        except pyrage.DecryptError:
            raise RestoreError("This key doesn't open this backup (or the file isn't an encrypted Keevah backup)."
                               ) from None


def _backend_address(root: Path) -> tuple[str, int]:
    url = None
    env = root / ".env"
    if env.is_file():
        from dotenv import dotenv_values

        url = dotenv_values(env).get("BACKEND_URL")
    parts = urlsplit(url or DEFAULT_BACKEND_URL)
    return parts.hostname or "127.0.0.1", parts.port or (443 if parts.scheme == "https" else 80)


def _refuse_while_backend_answers(root: Path) -> None:
    host, port = _backend_address(root)
    try:
        with socket.create_connection((host, port), timeout=1):
            pass
    except OSError:
        return
    raise RestoreError(f"The backend is still answering on {host}:{port}. Stop the backend and the telephony "
                       "service first, then run this again.", keep_staging=True)


def _check_database(path: Path) -> None:
    con = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        check = con.execute("PRAGMA integrity_check").fetchall()
    except sqlite3.Error:
        check = []
    finally:
        con.close()
    if check != [("ok",)]:
        raise RestoreError("The database in this backup fails its integrity check.")


def _key_note(manifest: dict, staging: Path) -> str:
    expected = manifest.get("db_key_fingerprint") or "?"
    found = None
    if (staging / ".env").is_file():
        from dotenv import dotenv_values

        found = dotenv_values(staging / ".env").get("DB_ENCRYPT_KEY")
    if found and key_fingerprint(found) == expected:
        return f"Database key · fingerprint {expected}, the one in this backup's .env."
    return (f"Warning · the .env in this backup doesn't hold the database key the backup was made with "
            f"(fingerprint {expected}). Put that DB_ENCRYPT_KEY in .env before starting Keevah, or encrypted "
            "settings and knowledge files won't open.")


def _configured_database(root: Path, staging: Path) -> set[Path]:
    """The SQLite files DATABASE_URL names in this folder's .env and in the backup's (read as plain text settings,
    never through Keevah's own settings, which need a working .env)."""
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    found = set()
    for env in (root / ".env", staging / ".env"):
        try:
            url = make_url(dotenv_values(env).get("DATABASE_URL") or "") if env.is_file() else None
        except ArgumentError:
            continue
        if url is not None and url.get_backend_name() == "sqlite" and url.database not in (None, "", ":memory:"):
            found.add((root / url.database).resolve())
    return found


def _is_sqlite_file(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _wrong_place(part: str, dest: Path, root: Path, staging: Path) -> str | None:
    """Why `dest` (resolved) isn't somewhere this part of a backup can go back to, or None when it is."""
    if not dest.is_relative_to(root):
        return f"outside {root}"
    if dest == root:
        return "which is the Keevah folder itself"
    top = dest.relative_to(root).parts[0]
    if top.lower() in NEVER_UNDER:
        return f"inside {top}/, where a backup never puts anything"
    if part in FOLDERS and (dest.exists() or dest.is_symlink()) and not dest.is_dir():
        return "where there's a file, not a folder"
    if part not in FOLDERS and dest.is_dir():
        return "where there's a folder, not a file"
    if part == "database" and dest.suffix != ".db" and dest not in _configured_database(root, staging) \
            and not _is_sqlite_file(dest):
        return "which isn't a database file Keevah is set to use (a .db file, DATABASE_URL's, or an existing one)"
    if part == "env" and dest.name != ".env":
        return "which isn't a file named .env"
    return None


def _inside(path: Path, folder: Path) -> bool:
    """`path` is `folder` or inside it, compared without case (a Mac's disk doesn't tell Data/ from data/)."""
    parts, within = [p.casefold() for p in path.parts], [p.casefold() for p in folder.parts]
    return parts[:len(within)] == within


def _refused(part: str, recorded: str, why: str, staging: Path) -> RestoreError:
    return RestoreError(f"The backup's {LABELS[part]} lived at {recorded}, {why}, so nothing was swapped in. Copy "
                        f"each part from {staging} to where it belongs yourself.", keep_staging=True)


def _plan(manifest: dict, root: Path, staging: Path) -> list[tuple[str, Path, Path]]:
    """(part, staged, destination) for every part this backup holds, all checked before anything moves."""
    plan, recorded_at = [], {}
    for part, member in MEMBERS.items():
        recorded = manifest["paths"].get(part)
        if not recorded:
            continue  # e.g. a backup made without a .env: the current one stays
        dest = (root / recorded).resolve()
        if why := _wrong_place(part, dest, root, staging):
            raise _refused(part, recorded, why, staging)
        plan.append((part, staging / member, dest))
        recorded_at[part] = recorded
    for part, _, dest in plan:  # one part swapped in inside another would be moved aside, or moved away, with it
        for other, _, other_dest in plan:
            if other != part and _inside(dest, other_dest):
                raise _refused(part, recorded_at[part], f"inside the {LABELS[other]} at {recorded_at[other]}",
                               staging)
    return plan


def _print_plan(plan: list[tuple[str, Path, Path]], applying: bool) -> None:
    print("Swapping each part in:" if applying else "With --apply, each part goes back to:")
    for part, _, dest in plan:
        print(f"  {LABELS[part]} → {dest}")


def _swap(plan: list[tuple[str, Path, Path]], stamp: str) -> list[str]:
    done = []
    for part, staged, dest in plan:
        # With the database go its write-ahead log and shared memory: an old log replayed onto the restored
        # database would damage it.
        old = [dest, *(dest.with_name(dest.name + s) for s in ("-wal", "-shm", "-journal"))] \
            if part == "database" else [dest]
        for path in old:
            if path.exists() or path.is_symlink():
                path.rename(path.with_name(f"{path.name}.before-restore-{stamp}"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        if staged.exists():
            shutil.move(staged, dest)
        elif part in FOLDERS:
            dest.mkdir(mode=0o700)  # the folder was empty when the backup was made
        done.append(str(dest))
    return done


def main(argv: list[str] | None = None, stdin=None) -> int:
    parser = argparse.ArgumentParser(description="Check, stage and (with --apply) restore a Keevah backup.")
    parser.add_argument("archive", type=Path, help="the backup file (.tar.gz.age, or .tar.gz with --decrypted)")
    parser.add_argument("--decrypted", action="store_true", help="the file was already decrypted elsewhere")
    parser.add_argument("--apply", action="store_true", help="swap the files in (the services must be stopped)")
    parser.add_argument("--root", type=Path, default=Path("."), help="the Keevah folder (default: here)")
    args = parser.parse_args(argv)
    stdin = stdin if stdin is not None else sys.stdin

    root = args.root.resolve()
    staging = root / STAGING
    try:
        if not args.archive.is_file():
            raise RestoreError(f"There's no file at {args.archive}.")
        if not root.is_dir():
            raise RestoreError(f"There's no folder at {root}.")
        if args.apply:
            _refuse_while_backend_answers(root)  # before asking for the key
        if staging.is_symlink() or (staging.exists() and not staging.is_dir()):
            raise RestoreError(f"{staging} isn't a folder; move it away first.")
        if staging.exists():
            shutil.rmtree(staging)  # an earlier restore's staging: this run replaces it
        staging.mkdir(mode=0o700)

        if args.decrypted:
            plain = args.archive
        else:
            identities = _identities(stdin)
            plain = staging / ".decrypted.tar.gz"
            try:
                _decrypt(args.archive, plain, identities)
            finally:
                del identities  # the key lives no longer than the decryption
        try:
            manifest = read_verified(plain, staging)
        finally:
            if plain != args.archive:
                plain.unlink(missing_ok=True)
        _check_database(staging / MEMBERS["database"])
        count = len(manifest["files"])
        print(f"Checked · {count} file{'s' if count != 1 else ''}, backup made {manifest.get('created_at', '?')} UTC "
              f"(Keevah {manifest.get('app_version', '?')}).")
        print(_key_note(manifest, staging))
        plan = _plan(manifest, root, staging)
        _print_plan(plan, args.apply)

        if not args.apply:
            print(f"Staged in {staging}. It holds your .env and database: delete it when you're done. To swap it "
                  "in, stop the backend and the telephony service and run this again with --apply.")
            return 0

        _refuse_while_backend_answers(root)  # again, right before anything moves
        stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
        try:
            done = _swap(plan, stamp)
        except OSError as exc:
            raise RestoreError(f"Stopped part way ({exc.strerror or type(exc).__name__}). What's left to swap in "
                               f"is in {staging}; files already replaced are kept as *.before-restore-{stamp}.",
                               keep_staging=True) from None
        shutil.rmtree(staging)
        print("Restored · " + ", ".join(done))
        print(f"The files they replaced are kept beside them as *.before-restore-{stamp}. Start the backend and "
              "the telephony service, then check the System page.")
        return 0
    except (RestoreError, ArchiveError, OSError) as exc:  # OSError: e.g. the disk filled while unpacking
        if not getattr(exc, "keep_staging", False) and staging.is_dir() and not staging.is_symlink():
            shutil.rmtree(staging, ignore_errors=True)  # nothing half-checked is left to copy by hand
        reason = f"{exc.strerror} ({exc.filename})" if isinstance(exc, OSError) and exc.strerror else exc
        print(f"Restore stopped: {reason}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
