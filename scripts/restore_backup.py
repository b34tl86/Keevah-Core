"""Restore a Keevah backup: check it, unpack it to <root>/restore-staging/, and with --apply swap it in.

From the Keevah folder (the packaged app: `keevah restore …`, which uses its data folder):
    python -m scripts.restore_backup keevah-backup-….tar.gz.age            check and stage (asks for the key)
    python -m scripts.restore_backup keevah-backup-….tar.gz.age --apply    ... then swap the files in
    python -m scripts.restore_backup backup.tar.gz --decrypted [--apply]   decrypted elsewhere (age -d)
    --root DIR    the Keevah folder to restore into (default: the current folder)
The restore helper (Settings → Backups → Restore) runs the last two steps on a backup the dashboard checked:
    python -m scripts.restore_backup --staged DIR --apply --root DIR --journal FILE [--status FILE --id ID]
    python -m scripts.restore_backup --rollback FILE                       put back what a restore replaced

The private key (the line starting AGE-SECRET-KEY-1) is read from standard input: pasted at a hidden prompt, or
piped in (`… < /media/usb/keevah-backup.key`, or from a password manager's command line). It is held in memory
only, for the decryption, and never written anywhere: not to the staging folder, a temporary file or the output.
Or decrypt the archive on another machine and pass the decrypted file with --decrypted: then no key is asked for.

Nothing is changed until the whole archive has been checked: the manifest, every file's sha256 and the database's
integrity. --apply refuses while the backend still answers on BACKEND_URL (stop the backend and the telephony
service first). Every file it replaces is kept beside the new one as <name>.before-restore-<time>, and listed in a
journal so --rollback can put it all back; it only ever writes inside --root. It doesn't read Keevah's settings, so
it works on a new machine.

The same server or another one: each server has a random id in its identity folder (data/identity/, never backed up
and never restored). On the server a backup came from, everything comes back, its secrets included (the backup
keeps them in a part of their own). On another server, the data comes back but this server keeps its own settings
file and keys: the saved data is re-encrypted from the backup's key to this server's key in the staging folder, and
the saved secrets (provider keys, phone system and email passwords, backup credentials) are left unreadable, to be
entered again; System health lists them. That needs Keevah installed and started once here first (its own keys
and id), and the backup's private key.

Where each part goes back to comes from the manifest, which nothing signs, so it's checked too, and printed before
anything moves: the database must be a .db file, the file DATABASE_URL names (in this folder's .env or the
backup's) or an existing SQLite database, and the settings a file named .env (keevah.env in the packaged app); the
knowledge files, unsaved call records, waiting audio and call recordings are folders; none may be --root itself, sit
inside another part, or sit inside Keevah's own code (backend/, frontend/, telephony/, scripts/, .git/, .venv/), the
staging folder or the identity folder. Otherwise nothing is swapped in: every part stays in restore-staging, to be
copied by hand. Call recordings come back per organisation: each organisation in the backup gets its recordings
folder replaced (the old one set aside beside it); one the backup left out (it doesn't keep recordings in backups)
keeps its live folder untouched.
"""
import argparse
import getpass
import json
import os
import shutil
import socket
import sqlite3
import sys
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

if __package__ in (None, ""):  # run as a file (python scripts/restore_backup.py): find the backend package
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pyrage
from pyrage import x25519

from backend.services import identity as server_identity
from backend.services.backup import rekey
from backend.services.backup.archive import (
    FOLDERS,
    KEYS,
    MANIFEST,
    MEMBERS,
    ArchiveError,
    check_staged,
    key_fingerprint,
    read_verified,
    split_env,
)

STAGING = "restore-staging"
JOURNAL = "restore-journal.json"
DEFAULT_BACKEND_URL = "http://127.0.0.1:8000"
KEY_PREFIX = "AGE-SECRET-KEY-1"
ENV_NAMES = (".env", server_identity.PACKAGED_ENV)
LABELS = {"database": "database", "env": ".env", "knowledge": "knowledge files",
          "failed_ingest": "unsaved call records", "waiting_audio": "waiting audio", "recordings": "call recordings"}
# A backup never puts anything here (compared without case: a Mac's disk doesn't tell Backend/ from backend/).
NEVER_UNDER = ("backend", "frontend", "telephony", "scripts", ".git", ".venv", STAGING)


class RestoreError(Exception):
    """Stops the restore with a plain reason. keep_staging: the checked files stay in restore-staging."""

    def __init__(self, message: str, keep_staging: bool = False):
        super().__init__(message)
        self.keep_staging = keep_staging


def identities_from_text(text: str) -> list:
    """The private key(s) in `text`, as pyrage identities. The text is never echoed, logged or saved."""
    lines = [line.strip() for line in text.splitlines() if line.strip().upper().startswith(KEY_PREFIX)]
    if not lines:
        raise RestoreError(f"No private key was given: paste the line that starts with {KEY_PREFIX}.")
    try:
        return [x25519.Identity.from_str(line) for line in lines]
    except pyrage.IdentityError:
        raise RestoreError("That isn't a valid age private key.") from None


def _identities(stdin) -> list:
    if stdin.isatty():
        text = getpass.getpass(f"Backup private key ({KEY_PREFIX}…, not shown): ")
    else:
        text = stdin.read()
    return identities_from_text(text)


def decrypt(archive: Path, dest: Path, identities: list) -> None:
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with open(archive, "rb") as reader, os.fdopen(fd, "wb") as writer:
        try:
            pyrage.decrypt_io(reader, writer, identities)
        except pyrage.DecryptError:
            raise RestoreError("This key doesn't open this backup (or the file isn't an encrypted Keevah backup)."
                               ) from None


def env_file(root: Path) -> Path:
    """This Keevah folder's settings file: .env, or keevah.env in the packaged app's data folder."""
    packaged = root / server_identity.PACKAGED_ENV
    return packaged if packaged.is_file() else root / ".env"


def _env_values(path: Path) -> dict:
    if not path.is_file():
        return {}
    from dotenv import dotenv_values

    return {k.upper(): v for k, v in dotenv_values(path).items() if v is not None}


def _backend_address(root: Path) -> tuple[str, int]:
    url = _env_values(env_file(root)).get("BACKEND_URL")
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


def check_database(path: Path) -> None:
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
    found = _env_values(staging / ".env").get("DB_ENCRYPT_KEY")
    if found and key_fingerprint(found) == expected:
        return f"Database key · fingerprint {expected}, the one in the restored .env."
    return (f"Warning · the restored .env doesn't hold the database key the backup was made with "
            f"(fingerprint {expected}). Put that DB_ENCRYPT_KEY in .env before starting Keevah, or encrypted "
            "settings and knowledge files won't open.")


# ------------------------------------------------------------------ the same server, or another one


def _private_write(path: Path, data: bytes) -> None:
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)


def _sha256(path: Path) -> str:
    import hashlib

    with open(path, "rb") as reader:
        return hashlib.file_digest(reader, "sha256").hexdigest()


def prepare(staging: Path, manifest: dict, root: Path, identities: list | None) -> dict:
    """Decide what comes back for this server and make the staging folder hold exactly that. Returns the decision,
    also written into the staged manifest ("restore") with fresh checksums for what it changed:
    - the same server (or a backup from before server ids): the .env comes back, with its secrets;
    - another server: the .env stays as this server's, the data is re-encrypted to this server's key, and the
      saved secrets stay under the old key (re-enter them)."""
    backup_id = manifest.get("server_id")
    here_id = server_identity.read_id(server_identity.folder_for(root))
    same = backup_id is None or backup_id == here_id
    has_env = MEMBERS["env"] in manifest["files"]
    decision = {"same_server": same, "backup_server_id": backup_id, "server_id": here_id, "env": "restore",
                "moved": 0, "left": 0, "secrets": "restored"}
    keys_text = _keys_text(staging, identities) if identities and (staging / KEYS).is_file() else None
    keys = _parse_env(keys_text) if keys_text is not None else None
    current = env_file(root)
    if same:
        if has_env and manifest.get("version", 1) >= 2:
            plain = (staging / MEMBERS["env"]).read_text(encoding="utf-8")
            if keys_text is not None:
                secret_text = keys_text
                decision["secrets"] = "restored"
            else:
                secret_text = split_env(current.read_text(encoding="utf-8"))[1] if current.is_file() else ""
                decision["secrets"] = "kept from this server" if manifest.get("secrets") else "none"
            body = plain + ("" if plain.endswith("\n") or not plain else "\n") + (secret_text or "")
            _private_write(staging / MEMBERS["env"], body.encode("utf-8"))
    else:
        if backup_id is not None and not here_id:
            raise RestoreError("This server has no id yet. Install Keevah here and start it once (it makes its own "
                               "keys and id), then restore.")
        new_key = _env_values(current).get("DB_ENCRYPT_KEY")
        if not new_key:
            raise RestoreError(f"This server has no DB_ENCRYPT_KEY in {current}. Install Keevah here and start it "
                               "once, then restore.")
        old_fingerprint = manifest.get("db_key_fingerprint")
        if key_fingerprint(new_key) != old_fingerprint:
            old_key = (keys or {}).get("DB_ENCRYPT_KEY")
            if not old_key or key_fingerprint(old_key) != old_fingerprint:
                raise RestoreError("Moving a backup to another server needs the backup's private key, to move the "
                                   "saved data to this server's key. Restore the .age file and paste the key.")
            counts = rekey.rekey_database(staging / MEMBERS["database"], old_key, new_key)
            moved_files = rekey.rekey_files(staging / MEMBERS["knowledge"], old_key, new_key)
            moved_files += rekey.rekey_files(staging / MEMBERS["recordings"], old_key, new_key)  # #32, same key
            decision.update(moved=counts["moved"] + moved_files, left=counts["left"])
        decision["env"] = "keep"
        decision["secrets"] = "left behind"
        if has_env:  # the old server's settings, without secrets, for reference
            stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
            reference = current.with_name(f"{current.name}.from-backup-{stamp}")
            decision["env_reference"] = str(reference)
    (staging / KEYS).unlink(missing_ok=True)  # opened (or not needed): never swapped in
    files = {name: _sha256(staging / name) for name in manifest["files"] if (staging / name).is_file()}
    manifest = {**manifest, "files": files, "restore": decision}
    _private_write(staging / MANIFEST, json.dumps(manifest, indent=2, sort_keys=True).encode())
    return manifest


def _parse_env(text: str) -> dict:
    import io

    from dotenv import dotenv_values

    return {k.upper(): v for k, v in dotenv_values(stream=io.StringIO(text)).items() if v is not None}


def _keys_text(staging: Path, identities: list) -> str:
    try:
        return pyrage.decrypt((staging / KEYS).read_bytes(), identities).decode("utf-8")
    except (pyrage.DecryptError, UnicodeDecodeError):
        raise ArchiveError("The backup's keys part can't be opened with this key.") from None


# ------------------------------------------------------------------ where each part goes


def _configured_database(root: Path, staging: Path) -> set[Path]:
    """The SQLite files DATABASE_URL names in this folder's .env and in the backup's (read as plain text settings,
    never through Keevah's own settings, which need a working .env)."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    found = set()
    for env in (env_file(root), staging / ".env"):
        try:
            url = make_url(_env_values(env).get("DATABASE_URL") or "") if env.is_file() else None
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


def _inside(path: Path, folder: Path) -> bool:
    """`path` is `folder` or inside it, compared without case (a Mac's disk doesn't tell Data/ from data/)."""
    parts, within = [p.casefold() for p in path.parts], [p.casefold() for p in folder.parts]
    return parts[:len(within)] == within


def _wrong_place(part: str, dest: Path, root: Path, staging: Path) -> str | None:
    """Why `dest` (resolved) isn't somewhere this part of a backup can go back to, or None when it is."""
    if not dest.is_relative_to(root):
        return f"outside {root}"
    if dest == root:
        return "which is the Keevah folder itself"
    top = dest.relative_to(root).parts[0]
    if top.lower() in NEVER_UNDER:
        return f"inside {top}/, where a backup never puts anything"
    if _inside(dest, staging.resolve()):
        return "inside the staging folder"
    if _inside(dest, server_identity.folder_for(root).resolve()):
        return "inside this server's identity folder, which a restore never writes"
    if part in FOLDERS and (dest.exists() or dest.is_symlink()) and not dest.is_dir():
        return "where there's a file, not a folder"
    if part not in FOLDERS and dest.is_dir():
        return "where there's a folder, not a file"
    if part == "database" and dest.suffix != ".db" and dest not in _configured_database(root, staging) \
            and not _is_sqlite_file(dest):
        return "which isn't a database file Keevah is set to use (a .db file, DATABASE_URL's, or an existing one)"
    if part == "env" and dest.name not in ENV_NAMES:
        return "which isn't a file named .env"
    return None


def _refused(part: str, recorded: str, why: str, staging: Path) -> RestoreError:
    return RestoreError(f"The backup's {LABELS[part]} lived at {recorded}, {why}, so nothing was swapped in. Copy "
                        f"each part from {staging} to where it belongs yourself.", keep_staging=True)


def _relative(recorded: str, old_root: str | None) -> str:
    """A part recorded as an absolute path under the old Keevah folder (the packaged app, before 1.13) goes back
    to the same place under this one."""
    if old_root and Path(recorded).is_absolute():
        try:
            return PurePosixPath(Path(recorded).relative_to(Path(old_root)).as_posix()).as_posix()
        except ValueError:
            return recorded
    return recorded


def plan(manifest: dict, root: Path, staging: Path) -> list[tuple[str, Path, Path]]:
    """(part, staged, destination) for every part this backup brings back, all checked before anything moves."""
    found, recorded_at = [], {}
    decision = manifest.get("restore") or {}
    for part, member in MEMBERS.items():
        recorded = manifest["paths"].get(part)
        if not recorded or (part == "env" and decision.get("env") == "keep"):
            continue  # e.g. a backup made without a .env, or another server's: the current one stays
        recorded = _relative(recorded, manifest.get("root"))
        dest = (root / recorded).resolve()
        if part == "env" and dest.name == ".env" and env_file(root).name == server_identity.PACKAGED_ENV:
            dest = env_file(root).resolve()  # the packaged app reads keevah.env
        if why := _wrong_place(part, dest, root, staging):
            raise _refused(part, recorded, why, staging)
        found.append((part, staging / member, dest))
        recorded_at[part] = recorded
    for part, _, dest in found:  # one part swapped in inside another would be moved aside, or moved away, with it
        for other, _, other_dest in found:
            if other != part and _inside(dest, other_dest):
                raise _refused(part, recorded_at[part], f"inside the {LABELS[other]} at {recorded_at[other]}",
                               staging)
    return _recordings_per_organisation(found)


def _recordings_per_organisation(found: list[tuple[str, Path, Path]]) -> list[tuple[str, Path, Path]]:
    """Call recordings come back one organisation at a time: each organisation in the backup gets its folder
    replaced (the one it had set aside beside it, like any part); one the backup left out (it doesn't keep
    recordings in backups) keeps its live folder where it is, still reached by retention and erasure."""
    out = []
    for part, staged, dest in found:
        if part != "recordings":
            out.append((part, staged, dest))
            continue
        if staged.is_dir() and not staged.is_symlink():
            out.extend((part, org, dest / org.name) for org in sorted(staged.iterdir())
                       if org.name.isascii() and org.name.isdigit() and org.is_dir() and not org.is_symlink())
    return out


def _print_plan(parts: list[tuple[str, Path, Path]], applying: bool) -> None:
    print("Swapping each part in:" if applying else "With --apply, each part goes back to:")
    for part, _, dest in parts:
        print(f"  {LABELS[part]} → {dest}")


# ------------------------------------------------------------------ swapping in, and back out


def moves(parts: list[tuple[str, Path, Path]], stamp: str) -> list[dict]:
    """Every file move a swap makes, in order, without touching anything: the current files put aside
    ("aside"), then each staged part put in its place ("in")."""
    out = []
    for part, staged, dest in parts:
        # With the database go its write-ahead log and shared memory: an old log replayed onto the restored
        # database would damage it.
        old = [dest, *(dest.with_name(dest.name + s) for s in ("-wal", "-shm", "-journal"))] \
            if part == "database" else [dest]
        for path in old:
            out.append({"kind": "aside", "from": str(path), "to": str(path.with_name(f"{path.name}.before-restore-"
                                                                                      f"{stamp}"))})
        out.append({"kind": "in", "part": part, "from": str(staged), "to": str(dest)})
    return out


def _write_journal(journal: Path, done: list[dict], stamp: str) -> None:
    temp = journal.with_name(journal.name + ".tmp")
    _private_write(temp, json.dumps({"stamp": stamp, "done": done}).encode())
    os.replace(temp, journal)


def swap(parts: list[tuple[str, Path, Path]], stamp: str, journal: Path | None = None) -> list[str]:
    """Swap the staged parts in, writing each move to `journal` as it's made, so a rollback can undo it."""
    done, restored = [], []
    for move in moves(parts, stamp):
        src, dst = Path(move["from"]), Path(move["to"])
        if move["kind"] == "aside":
            if not (src.exists() or src.is_symlink()):
                continue
            src.rename(dst)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.exists():
                shutil.move(src, dst)
            elif move["part"] in FOLDERS:
                dst.mkdir(mode=0o700)  # the folder was empty when the backup was made
            else:
                continue
            restored.append(str(dst))
        done.append(move)
        if journal is not None:
            _write_journal(journal, done, stamp)
    return restored


def rollback(journal: Path) -> list[str]:
    """Undo a swap from its journal: remove what it put in, put back what it set aside (newest first)."""
    data = json.loads(journal.read_text(encoding="utf-8"))
    put_back = []
    for move in reversed(data.get("done", [])):
        src, dst = Path(move["from"]), Path(move["to"])
        if move["kind"] == "in":
            if dst.is_dir() and not dst.is_symlink():
                shutil.rmtree(dst)
            elif dst.exists() or dst.is_symlink():
                dst.unlink()
        elif dst.exists() or dst.is_symlink():
            dst.rename(src)
            put_back.append(str(src))
    journal.unlink(missing_ok=True)
    return put_back


def write_status(path: Path | None, run_id: str | None, step: str, outcome: str | None, detail: str | None,
                 requested_by: int | None = None) -> None:
    """The restore's step and outcome, for the dashboard: written whole (beside it, then renamed)."""
    if path is None:
        return
    value = {"id": run_id, "step": step, "outcome": outcome, "detail": detail, "requested_by": requested_by,
             "at": datetime.now().astimezone().isoformat(timespec="seconds")}
    temp = path.with_name(path.name + ".tmp")
    _private_write(temp, json.dumps(value).encode())
    os.replace(temp, path)


def apply_staged(staging: Path, root: Path, journal: Path, stamp: str) -> tuple[list[str], dict]:
    """Swap in a backup that's already checked and prepared in `staging` (by the dashboard, or this script)."""
    manifest = check_staged(staging)
    check_database(staging / MEMBERS["database"])
    parts = plan(manifest, root, staging)
    _print_plan(parts, True)
    decision = manifest.get("restore") or {}
    if decision.get("env_reference") and (staging / MEMBERS["env"]).is_file():
        shutil.copyfile(staging / MEMBERS["env"], decision["env_reference"])
        os.chmod(decision["env_reference"], 0o600)
    return swap(parts, stamp, journal), manifest


def _moved_note(decision: dict) -> str | None:
    if decision.get("same_server", True):
        return None
    return ("Moved from another server · this server keeps its own settings and keys. The saved data was moved to "
            f"this server's key ({decision.get('moved', 0)} items); {decision.get('left', 0)} saved secrets (provider "
            "keys, phone system and email passwords, backup credentials) must be entered again: System health lists "
            "them once Keevah is running." + (f" The backup's settings, without secrets, are in "
                                             f"{decision['env_reference']}." if decision.get("env_reference") else ""))


def main(argv: list[str] | None = None, stdin=None) -> int:
    parser = argparse.ArgumentParser(description="Check, stage and (with --apply) restore a Keevah backup.")
    parser.add_argument("archive", type=Path, nargs="?",
                        help="the backup file (.tar.gz.age, or .tar.gz with --decrypted)")
    parser.add_argument("--decrypted", action="store_true", help="the file was already decrypted elsewhere")
    parser.add_argument("--apply", action="store_true", help="swap the files in (the services must be stopped)")
    parser.add_argument("--root", type=Path, default=Path("."), help="the Keevah folder (default: here)")
    parser.add_argument("--staged", type=Path, help="a folder the dashboard checked and prepared (the helper)")
    parser.add_argument("--journal", type=Path, help="where the moves are written, for --rollback")
    parser.add_argument("--status", type=Path, help="a file to write the outcome to (the helper)")
    parser.add_argument("--id", help="the restore request's id, for --status")
    parser.add_argument("--by", type=int, help="who asked for it (a user id), for --status")
    parser.add_argument("--rollback", type=Path, metavar="JOURNAL", help="undo a restore from its journal")
    args = parser.parse_args(argv)
    stdin = stdin if stdin is not None else sys.stdin

    if args.rollback:
        try:
            put_back = rollback(args.rollback)
        except (OSError, ValueError) as exc:
            print(f"Rollback stopped: {exc}", file=sys.stderr)
            return 1
        print("Put back · " + (", ".join(put_back) or "nothing to put back"))
        return 0

    root = args.root.resolve()
    if args.staged:
        return _apply_prepared(args, root)
    if args.archive is None:
        parser.error("name the backup file")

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

        identities = None
        if args.decrypted:
            plain = args.archive
        else:
            identities = _identities(stdin)
            plain = staging / ".decrypted.tar.gz"
            decrypt(args.archive, plain, identities)
        try:
            manifest = read_verified(plain, staging)
        finally:
            if plain != args.archive:
                plain.unlink(missing_ok=True)
        check_database(staging / MEMBERS["database"])
        try:
            manifest = prepare(staging, manifest, root, identities)
        finally:
            del identities  # the key lives no longer than the decryption
        count = len(manifest["files"])
        print(f"Checked · {count} file{'s' if count != 1 else ''}, backup made {manifest.get('created_at', '?')} UTC "
              f"(Keevah {manifest.get('app_version', '?')}).")
        decision = manifest.get("restore") or {}
        if note := _moved_note(decision):
            print(note)
        elif MEMBERS["env"] in manifest["files"]:
            print(_key_note(manifest, staging))
        parts = plan(manifest, root, staging)
        _print_plan(parts, args.apply)

        if not args.apply:
            print(f"Staged in {staging}. It holds your .env and database: delete it when you're done. To swap it "
                  "in, stop the backend and the telephony service and run this again with --apply.")
            return 0

        _refuse_while_backend_answers(root)  # again, right before anything moves
        stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
        journal = args.journal or root / JOURNAL
        try:
            if decision.get("env_reference") and (staging / MEMBERS["env"]).is_file():
                shutil.copyfile(staging / MEMBERS["env"], decision["env_reference"])
            done = swap(parts, stamp, journal)
        except OSError as exc:
            raise RestoreError(f"Stopped part way ({exc.strerror or type(exc).__name__}). What's left to swap in "
                               f"is in {staging}; files already replaced are kept as *.before-restore-{stamp} "
                               f"(python -m scripts.restore_backup --rollback {journal} puts them back).",
                               keep_staging=True) from None
        shutil.rmtree(staging)
        journal.unlink(missing_ok=True)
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


def _apply_prepared(args, root: Path) -> int:
    """The helper's step: swap in a backup the dashboard checked. Writes its outcome to --status."""
    staging = args.staged.resolve()
    journal = args.journal or staging.parent / JOURNAL
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    try:
        if not args.apply:
            raise RestoreError("--staged needs --apply.")
        _refuse_while_backend_answers(root)
        write_status(args.status, args.id, "restoring", None, None, args.by)
        done, manifest = apply_staged(staging, root, journal, stamp)
    except (RestoreError, ArchiveError, OSError) as exc:
        reason = f"{exc.strerror} ({exc.filename})" if isinstance(exc, OSError) and exc.strerror else str(exc)
        if journal.is_file():
            try:
                rollback(journal)
                reason += " Everything was put back as it was."
            except (OSError, ValueError) as undo:
                reason += f" Putting things back failed too ({undo}); see *.before-restore-{stamp}."
        write_status(args.status, args.id, "done", "failed", reason, args.by)
        print(f"Restore stopped: {reason}", file=sys.stderr)
        return 1
    shutil.rmtree(staging, ignore_errors=True)
    detail = f"Restored the backup made {manifest.get('created_at', '?')} UTC."
    if note := _moved_note(manifest.get("restore") or {}):
        detail += " " + note
    write_status(args.status, args.id, "restored", None, detail, args.by)  # the helper says "succeeded" once it answers
    print("Restored · " + ", ".join(done))
    return 0


if __name__ == "__main__":
    sys.exit(main())
