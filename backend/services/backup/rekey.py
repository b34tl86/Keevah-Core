"""Moving a backup to another server: this server's secrets stay behind, the data comes along.

Saved data (call transcripts and summaries, knowledge files, two-step secrets) is encrypted with DB_ENCRYPT_KEY. On
another server a restore re-encrypts it from the backup's key to the new server's own key. The secrets listed in
SECRETS (provider keys, PBX passwords, email and backup credentials) are left as they are, under the old key, which
the new server doesn't have: they can't be read there and show as "Re-enter after moving servers".

Pure SQLite and Fernet: nothing here reads Keevah's settings, so the restore script can use it on any machine.
"""
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

TOKEN_START = "gAAAAA"  # every Fernet token starts so (version byte 0x80, then the time)


@dataclass(frozen=True)
class Secret:
    label: str  # what to re-enter, in plain words
    where: str  # the dashboard page to enter it on
    table: str
    column: str
    setting: str | None = None  # for system_settings: the setting's key
    path: tuple[str, ...] = ()  # and where in its JSON value


SECRETS: tuple[Secret, ...] = (
    Secret("Gemini API key", "/settings/ai-models", "system_settings", "value", "gemini_api_key", ("key_enc",)),
    Secret("Ask for help Gemini key", "/settings/ai-models", "system_settings", "value", "guide_gemini_api_key",
           ("key_enc",)),
    Secret("Email server password", "/settings/email", "system_settings", "value", "email_settings",
           ("smtp_password_enc",)),
    Secret("Backup location password", "/settings/backups", "system_settings", "value", "backup_settings",
           ("location", "password_enc")),
    Secret("Backup location secret key", "/settings/backups", "system_settings", "value", "backup_settings",
           ("location", "secret_access_key_enc")),
    Secret("Backup location password", "/settings/backups", "system_settings", "value", "backup_settings",
           ("previous_location", "password_enc")),
    Secret("Backup location secret key", "/settings/backups", "system_settings", "value", "backup_settings",
           ("previous_location", "secret_access_key_enc")),
    Secret("GitHub token for updates", "/system", "system_settings", "value", "github_token", ("token_enc",)),
    Secret("Google calendar app secret", "/settings/calendar-apps", "system_settings", "value", "calendar_apps",
           ("google", "client_secret_enc")),
    Secret("Microsoft calendar app secret", "/settings/calendar-apps", "system_settings", "value", "calendar_apps",
           ("microsoft", "client_secret_enc")),
    Secret("Phone system manager (AMI) password", "/settings/phone-system", "tenants", "ami_password_enc"),
    Secret("Phone system SIP password", "/settings/phone-system", "tenants", "sip_password_enc"),
    Secret("Organisation email server password", "/settings/email-summaries", "tenants", "smtp_password_enc"),
)
_SECRET_COLUMNS = {(s.table, s.column) for s in SECRETS if s.setting is None}
_SECRET_PATHS = {(s.setting, s.path) for s in SECRETS if s.setting is not None}


def _walk(value, path: tuple[str, ...], setting: str, old: Fernet, new: Fernet, counts: dict):
    """A JSON value with each Fernet token in it re-encrypted, except the secrets."""
    if isinstance(value, dict):
        return {k: _walk(v, (*path, k), setting, old, new, counts) for k, v in value.items()}
    if isinstance(value, list):
        return [_walk(v, (*path, str(i)), setting, old, new, counts) for i, v in enumerate(value)]
    if isinstance(value, str) and value.startswith(TOKEN_START):
        if (setting, path) in _SECRET_PATHS:
            counts["left"] += 1
            return value
        return _again(value, old, new, counts)
    return value


def _again(token: str, old: Fernet, new: Fernet, counts: dict) -> str:
    try:
        plain = old.decrypt(token.encode())
    except InvalidToken:
        return token  # not one of the old key's (or not a token at all): left alone
    counts["moved"] += 1
    return new.encrypt(plain).decode()


def _text_columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in con.execute(f'PRAGMA table_info("{table}")')
            if (row[2] or "").upper() in ("TEXT", "JSON", "") or "CHAR" in (row[2] or "").upper()]


def rekey_database(path: Path, old_key: str, new_key: str) -> dict:
    """Re-encrypt every saved value in the SQLite file at `path` from `old_key` to `new_key`, leaving SECRETS under
    the old key. Returns {"moved": n, "left": n}. One transaction: all of it or none."""
    old, new = Fernet(old_key.encode()), Fernet(new_key.encode())
    counts = {"moved": 0, "left": 0}
    con = sqlite3.connect(path)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                            "AND name NOT LIKE 'sqlite_%'")]
        with con:
            for table in tables:
                for column in _text_columns(con, table):
                    rows = con.execute(f'SELECT rowid, "{column}" FROM "{table}" WHERE "{column}" LIKE ? '
                                       f'OR "{column}" LIKE ?', (f"{TOKEN_START}%", "{%")).fetchall()
                    for rowid, value in rows:
                        if not isinstance(value, str):
                            continue
                        if table == "system_settings" and column == "value":
                            key = con.execute('SELECT "key" FROM system_settings WHERE rowid = ?', (rowid,)).fetchone()
                            try:
                                data = json.loads(value)
                            except ValueError:
                                continue
                            changed = json.dumps(_walk(data, (), key[0] if key else "", old, new, counts))
                        elif value.startswith(TOKEN_START):
                            if (table, column) in _SECRET_COLUMNS:
                                counts["left"] += 1
                                continue
                            changed = _again(value, old, new, counts)
                        else:
                            continue
                        if changed != value:
                            con.execute(f'UPDATE "{table}" SET "{column}" = ? WHERE rowid = ?', (changed, rowid))
    finally:
        con.close()
    return counts


def rekey_files(folder: Path, old_key: str, new_key: str) -> int:
    """Re-encrypt each file under `folder` (the knowledge files) from the old key to the new one. A file the old
    key doesn't open is left as it was. Returns how many were re-encrypted."""
    old, new = Fernet(old_key.encode()), Fernet(new_key.encode())
    moved = 0
    for path in _files(folder):
        data = path.read_bytes()
        try:
            plain = old.decrypt(data)
        except InvalidToken:
            continue
        path.write_bytes(new.encrypt(plain))
        moved += 1
    return moved


def _files(folder: Path) -> Iterator[Path]:
    if not folder.is_dir():
        return
    for path in sorted(folder.rglob("*")):
        if path.is_file() and not path.is_symlink():
            yield path


# ------------------------------------------------------------------ what to re-enter (the running app)


def needs_reentry(db) -> list[dict]:
    """The saved secrets this server's key can't open: each one's label, page and how many there are. Empty on a
    server that hasn't moved."""
    from sqlalchemy import text

    from backend.services.crypto import decrypt_value

    def unreadable(token) -> bool:
        if not isinstance(token, str) or not token.startswith(TOKEN_START):
            return False
        try:
            decrypt_value(token)
        except InvalidToken:
            return True
        return False

    found: dict[tuple[str, str], int] = {}
    for secret in SECRETS:
        if secret.setting is None:
            values = [r[0] for r in db.execute(text(f'SELECT "{secret.column}" FROM "{secret.table}"'))]
        else:
            row = db.execute(text("SELECT value FROM system_settings WHERE key = :k"), {"k": secret.setting}).first()
            value = row[0] if row else None
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except ValueError:
                    value = None
            for part in secret.path:
                value = value.get(part) if isinstance(value, dict) else None
            values = [value]
        count = sum(1 for v in values if unreadable(v))
        if count:
            found[(secret.label, secret.where)] = found.get((secret.label, secret.where), 0) + count
    return [{"label": label, "where": where, "count": count} for (label, where), count in found.items()]
