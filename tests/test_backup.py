"""Nightly encrypted backups (System page → Backups) and the restore script.

Everything runs on a fake installation in a temporary folder: a fake `.env` with made-up values, a small SQLite
database, a knowledge file and a failed-ingest record. Nothing reads the developer's real `.env`, database or
folders, and no test prints what is inside an archive: contents are compared by sha256 only. The backup target is
a temporary folder; age keys are generated per test.
"""
import hashlib
import io
import json
import os
import shutil
import socket
import sqlite3
import stat
import tarfile
import threading
import time
from datetime import UTC, datetime, timedelta

import pyrage
import pytest
from pyrage import x25519
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.config import settings
from backend.models import AuditEvent, Incident, SystemSetting
from backend.services import alerts
from backend.services import identity as server_identity
from backend.services.alerts.engine import AlertEngine
from backend.services.backup import BackupError, archive, runner
from backend.services.backup.targets import FolderTarget
from scripts import restore_backup
from tests.test_alerts import Clock, Outbox

H = {"X-CSRF-Token": "test-csrf-token"}
NOW = datetime(2026, 10, 26, 2, 30, 0)  # naive UTC, like every stored time
OLD_NAMES = [f"keevah-backup-2026102{d}T023000Z.tar.gz.age" for d in range(5)]
# Made-up values that must never show in an encrypted archive.
PLAIN_MARKERS = (b"fake-gemini-key-for-tests", b"knowledge-file-body", b"failed-ingest-body", b"SQLite format 3")


def digest(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def closed_port() -> int:
    """A loopback port nothing listens on (so the restore's "is the backend running" check passes)."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def fake_env(port: int) -> str:
    return ("GEMINI_API_KEY=fake-gemini-key-for-tests\n"
            f"DB_ENCRYPT_KEY={settings.db_encrypt_key}\n"
            f"BACKEND_URL=http://127.0.0.1:{port}\n")


def make_install(root, rows: int = 200) -> archive.Sources:
    """A fake Keevah folder: .env, a WAL-mode database, a knowledge file and a failed-ingest record."""
    (root / "data" / "knowledge" / "1" / "2").mkdir(parents=True)
    (root / "data" / "knowledge" / "1" / "2" / "original.pdf.enc").write_bytes(b"knowledge-file-body " * 50)
    (root / "logs" / "failed_ingest").mkdir(parents=True)
    (root / "logs" / "failed_ingest" / "call-1.json.enc").write_bytes(b"failed-ingest-body")
    (root / ".env").write_text(fake_env(closed_port()))
    con = sqlite3.connect(root / "keevah.db")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
    con.executemany("INSERT INTO notes (body) VALUES (?)", [("note " * 40,)] * rows)
    con.commit()
    con.close()
    return archive.Sources(root=root, database=root / "keevah.db", env_file=root / ".env",
                           knowledge=root / "data" / "knowledge", failed_ingest=root / "logs" / "failed_ingest")


def rows_in(path) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT count(*) FROM notes").fetchone()[0]
    finally:
        con.close()


def key_file(identity) -> str:
    """What `age-keygen` writes: two comment lines, then the private key."""
    return (f"# created: 2026-10-26T00:00:00Z\n# public key: {identity.to_public()}\n{identity}\n")


class NoStdin:
    """Stands in for standard input where nothing may be read from it."""

    def isatty(self) -> bool:
        return False

    def read(self, *_):
        raise AssertionError("stdin must not be read here")


@pytest.fixture
def live(tmp_path):
    root = tmp_path / "live"
    root.mkdir()
    return make_install(root)


@pytest.fixture
def identity():
    return x25519.Identity.generate()


@pytest.fixture
def recipient(identity) -> str:
    return str(identity.to_public())


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "backups"
    path.mkdir(mode=0o700)
    return path


@pytest.fixture
def configured(monkeypatch, folder, recipient):
    """BACKUP_DIR and BACKUP_AGE_RECIPIENT set, as an operator would in .env."""
    monkeypatch.setattr(settings, "backup_dir", str(folder))
    monkeypatch.setattr(settings, "backup_age_recipient", recipient)
    return folder


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def outbox():
    return Outbox()


@pytest.fixture
def alert_engine(factory, clock, outbox):
    """The running alert engine, past its quiet first two minutes, installed as the app does it."""
    eng = AlertEngine(factory, notify=outbox, now=clock, tz=UTC)
    clock.advance(minutes=3)
    alerts.install(eng)
    yield eng
    alerts.install(None)


def build(sources, tmp_path, name="staging", recipient=None):
    staging = tmp_path / name
    staging.mkdir(mode=0o700)
    return archive.build(staging, sources=sources, recipient_text=recipient)


def same_server(root, tmp_path):
    """`root` is the server the backups in tmp_path/live came from: it has that installation's id."""
    source = tmp_path / "live" / "data" / "identity"
    if source.is_dir():
        shutil.copytree(source, root / "data" / "identity", dirs_exist_ok=True)
    return root


def env_values(path) -> dict:
    from dotenv import dotenv_values

    return dict(dotenv_values(path))


def restored_root(tmp_path, name="restored", same=True):
    """An installation to restore into, with older files of its own in every place a restore writes. By default
    it's the server the backup came from (it has that server's id)."""
    root = tmp_path / name
    if same:
        same_server(root, tmp_path)
    (root / "data" / "knowledge").mkdir(parents=True)
    (root / "data" / "knowledge" / "old.txt").write_text("an older knowledge file")
    (root / "logs" / "failed_ingest").mkdir(parents=True)
    (root / "logs" / "failed_ingest" / "old.json.enc").write_text("older record")
    (root / ".env").write_text("OLD_SETTING=1\n" + f"BACKEND_URL=http://127.0.0.1:{closed_port()}\n")
    con = sqlite3.connect(root / "keevah.db")
    con.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
    con.commit()
    con.close()
    (root / "keevah.db-wal").write_bytes(b"a stale write-ahead log that must not meet the restored database")
    return root


def status_row(db) -> dict | None:
    db.expire_all()
    row = db.get(SystemSetting, runner.STATUS_KEY)
    return row.value if row else None


def store_status(factory, **value) -> None:
    with factory() as db:
        db.merge(SystemSetting(key=runner.STATUS_KEY, value=value))
        db.commit()


# ------------------------------------------------------------------ the archive


def test_backup_consistent_while_writing(tmp_path, live):
    """SQLite's online backup copies one consistent moment while the app keeps writing."""
    stop, written, errors = threading.Event(), [0], []

    def writer():
        con = sqlite3.connect(live.database, timeout=10)
        try:
            while not stop.is_set():
                con.execute("INSERT INTO notes (body) VALUES (?)", ("written during the backup " * 20,))
                con.commit()
                written[0] += 1
        except sqlite3.Error as exc:  # pragma: no cover - reported below
            errors.append(type(exc).__name__)
        finally:
            con.close()

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while written[0] < 20 and time.monotonic() < deadline:
            time.sleep(0.005)
        during = written[0]
        path = build(live, tmp_path)
        after = written[0]
    finally:
        stop.set()
        thread.join(10)
    assert errors == [] and during >= 20 and after > during  # the app really was writing all along

    out = tmp_path / "out"
    archive.read_verified(path, out)
    con = sqlite3.connect(out / "database.db")
    try:
        assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"  # one self-contained file
    finally:
        con.close()
    assert 200 + during <= rows_in(out / "database.db") <= 200 + written[0]


def test_backup_includes_knowledge_env_and_failed_ingest(tmp_path, live, recipient, identity):
    path = build(live, tmp_path, recipient=recipient)
    with tarfile.open(path, "r:gz") as tar:
        names = set(tar.getnames())
        manifest = json.loads(tar.extractfile("manifest.json").read())
        inside = {name: hashlib.sha256(tar.extractfile(name).read()).hexdigest() for name in manifest["files"]}

    expected = {
        "knowledge/1/2/original.pdf.enc": live.knowledge / "1" / "2" / "original.pdf.enc",
        "failed_ingest/call-1.json.enc": live.failed_ingest / "call-1.json.enc",
    }
    assert names == {"manifest.json", "database.db", ".env", "keys.age", *expected}
    assert manifest["version"] == archive.MANIFEST_VERSION == 2
    assert manifest["server_id"] == server_identity.read_id(live.root / "data" / "identity")
    assert manifest["edition"] == "self-hosted"
    assert manifest["secrets"] == ["DB_ENCRYPT_KEY", "GEMINI_API_KEY"]  # names only
    with tarfile.open(path, "r:gz") as tar:
        plain_env = tar.extractfile(".env").read()
        keys = pyrage.decrypt(tar.extractfile("keys.age").read(), [identity])
    assert b"fake-gemini-key-for-tests" not in plain_env and b"DB_ENCRYPT_KEY" not in plain_env
    assert b"BACKEND_URL" in plain_env
    assert b"fake-gemini-key-for-tests" in keys and b"DB_ENCRYPT_KEY" in keys
    assert manifest["db_key_fingerprint"] == hashlib.sha256(settings.db_encrypt_key.encode()).hexdigest()[:16]
    assert manifest["paths"] == {"database": "keevah.db", "env": ".env", "knowledge": "data/knowledge",
                                 "failed_ingest": "logs/failed_ingest"}
    assert set(manifest["files"]) == {"database.db", ".env", "keys.age", *expected}
    for name, original in expected.items():
        assert manifest["files"][name] == inside[name] == digest(original), name
    assert manifest["files"]["database.db"] == inside["database.db"]


def test_backup_encrypted_to_recipient_and_restorable_with_identity(tmp_path, live, identity, recipient, capsys):
    sealed = archive.encrypt(build(live, tmp_path, recipient=recipient), recipient)
    data = sealed.read_bytes()
    assert data.startswith(b"age-encryption.org/v1\n")
    assert [m for m in PLAIN_MARKERS if m in data] == []
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(data, [x25519.Identity.generate()])  # only the matching private key opens it

    root = same_server(tmp_path / "restored", tmp_path)
    root.mkdir(exist_ok=True)
    assert restore_backup.main([str(sealed), "--root", str(root)], stdin=io.StringIO(key_file(identity))) == 0
    staged = root / "restore-staging"
    assert env_values(staged / ".env") == env_values(live.env_file)  # the secrets came back from the keys part
    assert not (staged / "keys.age").exists()
    assert digest(staged / "knowledge" / "1" / "2" / "original.pdf.enc") == digest(
        live.knowledge / "1" / "2" / "original.pdf.enc")
    assert digest(staged / "failed_ingest" / "call-1.json.enc") == digest(live.failed_ingest / "call-1.json.enc")
    assert rows_in(staged / "database.db") == 200
    assert not (root / "keevah.db").exists()  # without --apply nothing is swapped in

    wrong = x25519.Identity.generate()
    assert restore_backup.main([str(sealed), "--root", str(root)], stdin=io.StringIO(f"{wrong}\n")) == 1
    assert "doesn't open this backup" in capsys.readouterr().err
    assert not staged.exists()


# ------------------------------------------------------------------ the restore script


def test_restore_from_decrypted_archive(tmp_path, live):
    """Decrypted on another machine (age -d), then restored from the plain archive; the key is never asked for."""
    plain = build(live, tmp_path)
    root = restored_root(tmp_path)

    code = restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(root)], stdin=NoStdin())

    assert code == 0
    # Without the key the keys part stays shut: the backup's settings come back with this server's secrets (none).
    assert env_values(root / ".env") == {"BACKEND_URL": env_values(live.env_file)["BACKEND_URL"]}
    assert rows_in(root / "keevah.db") == 200
    assert not (root / "keevah.db-wal").exists()  # the old log was moved aside with the old database
    assert sorted(p.name for p in (root / "data" / "knowledge").rglob("*") if p.is_file()) == ["original.pdf.enc"]
    assert sorted(p.name for p in (root / "logs" / "failed_ingest").iterdir()) == ["call-1.json.enc"]
    aside = sorted(p.name.split(".before-restore-")[0] for p in root.rglob("*.before-restore-*"))
    assert aside == [".env", "failed_ingest", "keevah.db", "keevah.db-wal", "knowledge"]
    assert not (root / "restore-staging").exists()


def test_restoring_a_v1_21_0_backup_starts_on_the_keevah_theme_with_fira_sans(tmp_path):
    """#22: a backup from before themes has no theme, colour or font columns and no brand_fonts table. Restored and
    started (create_all, then the migrations, as the app's start-up runs them), its organisation is on the Keevah
    theme with Fira Sans, and the font table is there, empty."""
    from sqlalchemy import text

    from backend.database import Base, get_engine, run_migrations
    from tests.conftest import make_tenant

    root = tmp_path / "live"
    root.mkdir()
    sources = make_install(root, rows=1)
    old = get_engine(f"sqlite:///{sources.database}")
    Base.metadata.create_all(old)
    with Session(old) as db:
        tenant_id = make_tenant(db, "Branded in 1.21", "old").id
    with old.begin() as conn:  # the v1.21.0 shape
        conn.execute(text("UPDATE tenants SET branding_allowed = 1, brand_color = '#ffd200'"))
        for column in ("theme", "accent_color", "sidebar_color", "font", "signin_welcome"):
            conn.execute(text(f"ALTER TABLE tenants DROP COLUMN {column}"))
        conn.execute(text("DROP TABLE brand_fonts"))
    old.dispose()
    plain = build(sources, tmp_path)
    target = restored_root(tmp_path)

    assert restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(target)], stdin=NoStdin()) == 0

    restored = get_engine(f"sqlite:///{target / 'keevah.db'}")
    try:
        Base.metadata.create_all(restored)
        run_migrations(restored)
        with restored.connect() as conn:
            row = conn.execute(text("SELECT theme, font, accent_color, sidebar_color, brand_color FROM tenants "
                                    "WHERE id = :id"), {"id": tenant_id}).one()
            assert tuple(row) == ("keevah", "fira_sans", None, None, "#ffd200")
            assert conn.execute(text("SELECT count(*) FROM brand_fonts")).scalar() == 0
    finally:
        restored.dispose()


def test_a_backup_keeps_who_calls_can_be_emailed_to_and_an_older_one_restores_on_domains(tmp_path):
    """staff_share_mode travels with the organisation; a backup from before it (v1.23.0) has no such column, and
    restored and started it is "domains", v1.23.0's own rule, so nobody new is offered."""
    from sqlalchemy import text

    from backend.database import Base, get_engine, run_migrations
    from tests.conftest import make_tenant

    for name, drop in (("kept", False), ("older", True)):
        root = tmp_path / name / "live"
        root.mkdir(parents=True)
        sources = make_install(root, rows=1)
        old = get_engine(f"sqlite:///{sources.database}")
        Base.metadata.create_all(old)
        with Session(old) as db:
            tenant_id = make_tenant(db, f"Org {name}", name).id
        with old.begin() as conn:
            conn.execute(text("UPDATE tenants SET staff_share_mode = 'anyone'"))
            if drop:
                conn.execute(text("ALTER TABLE tenants DROP COLUMN staff_share_mode"))
        old.dispose()
        plain = build(sources, tmp_path / name)
        target = restored_root(tmp_path / name)

        assert restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(target)], stdin=NoStdin()) == 0

        restored = get_engine(f"sqlite:///{target / 'keevah.db'}")
        try:
            Base.metadata.create_all(restored)
            run_migrations(restored)
            with restored.connect() as conn:
                mode = conn.execute(text("SELECT staff_share_mode FROM tenants WHERE id = :id"),
                                    {"id": tenant_id}).scalar_one()
            assert mode == ("domains" if drop else "anyone"), name
        finally:
            restored.dispose()


def test_restore_refuses_bad_checksum(tmp_path, live, capsys):
    plain = build(live, tmp_path)
    tampered = tmp_path / "tampered.tar.gz"
    with tarfile.open(plain, "r:gz") as src, tarfile.open(tampered, "w:gz") as out:
        for member in src.getmembers():
            body = src.extractfile(member).read()
            if member.name == "knowledge/1/2/original.pdf.enc":
                body = body.replace(b"knowledge", b"KNOWLEDGE", 1)
            member.size = len(body)
            out.addfile(member, io.BytesIO(body))
    root = restored_root(tmp_path)
    before = {p: digest(p) for p in root.rglob("*") if p.is_file()}

    code = restore_backup.main([str(tampered), "--decrypted", "--apply", "--root", str(root)], stdin=NoStdin())

    assert code == 1
    assert "knowledge/1/2/original.pdf.enc doesn't match its checksum" in capsys.readouterr().err
    assert {p: digest(p) for p in root.rglob("*") if p.is_file()} == before  # nothing was swapped in
    assert not (root / "restore-staging").exists()  # nor left half-checked to be copied by hand


@pytest.mark.parametrize("entry", ["../escaped.txt", "knowledge/link"])
def test_restore_refuses_entries_a_backup_never_holds(tmp_path, live, entry, capsys):
    plain = build(live, tmp_path)
    crafted = tmp_path / "crafted.tar.gz"
    with tarfile.open(plain, "r:gz") as src, tarfile.open(crafted, "w:gz") as out:
        for member in src.getmembers():
            out.addfile(member, src.extractfile(member))
        extra = tarfile.TarInfo(entry)
        if entry.endswith("link"):
            extra.type, extra.linkname = tarfile.SYMTYPE, str(tmp_path / "outside.txt")
            out.addfile(extra)
        else:
            extra.size = 4
            out.addfile(extra, io.BytesIO(b"oops"))
    root = restored_root(tmp_path)
    before = {p: digest(p) for p in root.rglob("*") if p.is_file()}

    code = restore_backup.main([str(crafted), "--decrypted", "--apply", "--root", str(root)], stdin=NoStdin())

    assert code == 1
    assert "something a backup never does" in capsys.readouterr().err
    assert not (root / "escaped.txt").exists() and not (tmp_path / "escaped.txt").exists()
    assert {p: digest(p) for p in root.rglob("*") if p.is_file()} == before
    assert not (root / "restore-staging").exists()


def test_restore_never_writes_identity(tmp_path, live, identity, recipient, capsys):
    sealed = archive.encrypt(build(live, tmp_path, recipient=recipient), recipient)
    root = restored_root(tmp_path)
    secret = str(identity)
    needles = [secret.encode(), secret.lower().encode()]

    def files_holding_the_key() -> list[str]:
        return [str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")
                if p.is_file() and any(n in p.read_bytes() for n in needles)]

    assert restore_backup.main([str(sealed), "--root", str(root)], stdin=io.StringIO(key_file(identity))) == 0
    assert (root / "restore-staging" / "database.db").exists()  # staged and kept, to be looked at
    assert files_holding_the_key() == []
    assert restore_backup.main([str(sealed), "--apply", "--root", str(root)],
                               stdin=io.StringIO(key_file(identity))) == 0
    assert rows_in(root / "keevah.db") == 200
    assert files_holding_the_key() == []
    out = capsys.readouterr()
    printed = any(n.decode() in out.out + out.err for n in needles)
    assert not printed


def test_restore_apply_refused_while_backend_answers(tmp_path, live, capsys):
    plain = build(live, tmp_path)
    root = restored_root(tmp_path)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        (root / ".env").write_text(f"BACKEND_URL=http://127.0.0.1:{listener.getsockname()[1]}\n")
        before = {p: digest(p) for p in root.rglob("*") if p.is_file()}

        code = restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(root)], stdin=NoStdin())

    assert code == 1
    assert "still answering" in capsys.readouterr().err
    assert {p: digest(p) for p in root.rglob("*") if p.is_file()} == before
    assert not (root / "restore-staging").exists()


def forged(plain, tmp_path, **paths):
    """The same archive with a manifest that says its parts lived elsewhere. The files, and their checksums, are
    untouched: only "paths" changes, which nothing signs."""
    out = tmp_path / "forged.tar.gz"
    with tarfile.open(plain, "r:gz") as src, tarfile.open(out, "w:gz") as dst:
        for member in src.getmembers():
            body = src.extractfile(member).read()
            if member.name == archive.MANIFEST:
                manifest = json.loads(body)
                manifest["paths"].update(paths)
                body = json.dumps(manifest).encode()
                member.size = len(body)
            dst.addfile(member, io.BytesIO(body))
    return out


def files_in(root) -> dict:
    return {p: digest(p) for p in root.rglob("*") if p.is_file() and "restore-staging" not in p.parts}


@pytest.mark.parametrize(("part", "recorded", "why"), [
    ("database", "backend/main.py", "inside backend/"),
    ("database", "backend/keevah.db", "inside backend/"),
    ("database", "Backend/keevah.db", "inside Backend/"),  # the same folder on a case-insensitive disk
    ("database", "frontend/keevah.db", "inside frontend/"),
    ("database", "telephony/keevah.db", "inside telephony/"),
    ("database", "scripts/keevah.db", "inside scripts/"),
    ("database", ".git/keevah.db", "inside .git/"),
    ("knowledge", ".venv/lib", "inside .venv/"),
    ("database", "data/keevah.dat", "isn't a database file Keevah is set to use"),
    ("database", "data/notes.txt", "isn't a database file Keevah is set to use"),
    ("env", "data/settings.txt", "isn't a file named .env"),
    ("knowledge", "keevah.db", "a file, not a folder"),
    ("database", "logs", "a folder, not a file"),
])
def test_restore_refuses_a_destination_a_backup_never_has(tmp_path, live, part, recorded, why, capsys):
    plain = forged(build(live, tmp_path), tmp_path, **{part: recorded})
    root = restored_root(tmp_path)
    (root / "backend").mkdir()
    (root / "backend" / "main.py").write_text("the app's own code")
    before = files_in(root)

    code = restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(root)], stdin=NoStdin())

    assert code == 1
    err = capsys.readouterr().err
    assert f"lived at {recorded}" in err and why in err and "nothing was swapped in" in err
    assert files_in(root) == before  # nothing moved, the code least of all
    assert (root / "restore-staging" / "database.db").is_file()  # left in staging, to be copied by hand


def odd_named_install(root, name):
    """A fake installation whose DATABASE_URL names a database file with an unusual extension."""
    live = make_install(root)
    live.database.rename(root / name)
    (root / "keevah.db-wal").unlink(missing_ok=True)
    (root / "keevah.db-shm").unlink(missing_ok=True)
    (root / ".env").write_text(fake_env(closed_port()) + f"DATABASE_URL=sqlite:///./{name}\n")
    return archive.Sources(root=root, database=root / name, env_file=root / ".env", knowledge=live.knowledge,
                           failed_ingest=live.failed_ingest)


@pytest.mark.parametrize("name", ["keevah.sqlite", "keevah.sqlite3", "keevah.store", "keevah"])
def test_restore_puts_back_the_database_under_its_configured_name(tmp_path, name):
    (tmp_path / "live").mkdir()
    sources = odd_named_install(tmp_path / "live", name)
    plain = build(sources, tmp_path)
    root = same_server(tmp_path / "fresh", tmp_path)
    root.mkdir(exist_ok=True)  # reinstalled: no database yet (a .env, so the restore never probes the default port)
    (root / ".env").write_text(f"BACKEND_URL=http://127.0.0.1:{closed_port()}\n")

    code = restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(root)], stdin=NoStdin())

    assert code == 0
    assert rows_in(root / name) == 200


def test_restore_over_an_existing_database_accepts_its_name(tmp_path, capsys):
    (tmp_path / "live").mkdir()
    sources = odd_named_install(tmp_path / "live", "keevah.store")
    plain = forged(build(sources, tmp_path), tmp_path, env=None)  # the backup has no .env to say what it's called
    root = restored_root(tmp_path)
    (root / "keevah.db").rename(root / "keevah.store")  # but this installation's database is already there

    code = restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(root)], stdin=NoStdin())

    assert code == 0, capsys.readouterr().err
    assert rows_in(root / "keevah.store") == 200


def test_restore_refuses_the_keevah_folder_itself(tmp_path, live, capsys):
    plain = forged(build(live, tmp_path), tmp_path, knowledge=".")
    root = restored_root(tmp_path)
    before = files_in(root)

    code = restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(root)], stdin=NoStdin())

    assert code == 1
    assert "lived at ., which is the Keevah folder itself" in capsys.readouterr().err
    assert files_in(root) == before and (root / "restore-staging").is_dir()


@pytest.mark.parametrize("paths", [
    {"database": "data/knowledge/keevah.db"},  # a file inside a folder part
    {"failed_ingest": "data/knowledge/failed"},  # one folder part inside another
    {"knowledge": "data", "failed_ingest": "data/failed"},
    {"failed_ingest": "data/knowledge"},  # two parts in one place
    {"database": "Data/knowledge/keevah.db"},  # the same folder on a case-insensitive disk
    {"failed_ingest": "DATA/KNOWLEDGE"},
])
def test_restore_refuses_parts_inside_each_other(tmp_path, live, paths, capsys):
    plain = forged(build(live, tmp_path), tmp_path, **paths)
    root = restored_root(tmp_path)
    before = files_in(root)

    code = restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(root)], stdin=NoStdin())

    assert code == 1
    err = capsys.readouterr().err
    assert "inside the" in err and "nothing was swapped in" in err
    assert files_in(root) == before and (root / "restore-staging").is_dir()


def test_restore_prints_every_destination_before_swapping(tmp_path, live, capsys):
    plain = build(live, tmp_path)
    root = restored_root(tmp_path)
    expected = [f"  database → {root / 'keevah.db'}", f"  .env → {root / '.env'}",
                f"  knowledge files → {root / 'data' / 'knowledge'}",
                f"  unsaved call records → {root / 'logs' / 'failed_ingest'}"]

    assert restore_backup.main([str(plain), "--decrypted", "--root", str(root)], stdin=NoStdin()) == 0
    checked = capsys.readouterr().out.splitlines()
    assert [line for line in checked if line.startswith("  ")] == expected  # shown before --apply is ever run

    assert restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(root)], stdin=NoStdin()) == 0
    applied = capsys.readouterr().out.splitlines()
    assert [line for line in applied if line.startswith("  ")] == expected
    assert applied.index(expected[-1]) < next(i for i, line in enumerate(applied) if line.startswith("Restored ·"))


# ------------------------------------------------------------------ the folder target and the run


def test_prunes_only_own_files_to_keep(tmp_path, live, factory, folder, recipient):
    target = FolderTarget(folder)
    seed = tmp_path / "seed.age"
    seed.write_bytes(b"an older archive")
    for name in OLD_NAMES:
        target.put(name, seed)
    outside = tmp_path / "outside.tar.gz.age"
    outside.write_bytes(b"not ours")
    others = ["notes.txt", "keevah-backup-20261019T023000Z.tar.gz", "other-20261019T023000Z.tar.gz.age",
              "keevah-backup-manual.tar.gz.age", "keevah-backup-20261019T023000Z.tar.gz.age.part"]
    for name in others:
        (folder / name).write_bytes(b"someone else's file")
    (folder / "keevah-backup-20261018T023000Z.tar.gz.age").mkdir()  # a folder named like an archive
    (folder / "keevah-backup-20261017T023000Z.tar.gz.age").symlink_to(outside)  # a link named like one
    assert target.list() == OLD_NAMES

    result = runner.run_backup(factory, target, NOW + timedelta(days=10), sources=live, recipient=recipient, keep=3)

    assert result.ok is True
    assert result.name == "keevah-backup-20261105T023000Z.tar.gz.age"
    assert target.list() == [*OLD_NAMES[-2:], result.name]
    for name in [*others, "keevah-backup-20261018T023000Z.tar.gz.age", "keevah-backup-20261017T023000Z.tar.gz.age"]:
        assert (folder / name).exists() or (folder / name).is_symlink(), name
    assert outside.read_bytes() == b"not ours"
    for bad in ("notes.txt", "../" + OLD_NAMES[-1], "keevah-backup-manual.tar.gz.age"):
        with pytest.raises(ValueError):
            target.delete(bad)


def test_archives_are_written_whole_and_private(tmp_path, live, factory, folder, recipient, monkeypatch):
    from backend.services.backup import targets

    source = tmp_path / "archive.age"
    source.write_bytes(b"x" * 300_000)
    real_copy = targets.shutil.copyfileobj

    seen = []

    def full_disk(src, dst, length=0):
        dst.write(src.read(1000))
        seen.extend(sorted(p.name for p in folder.iterdir()))  # what the folder shows while it's being written
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(targets.shutil, "copyfileobj", full_disk)
    with pytest.raises(BackupError, match="No space left on device"):
        FolderTarget(folder).put(OLD_NAMES[0], source)
    assert seen == [f"{OLD_NAMES[0]}.part"]  # never half an archive under its real name
    assert list(folder.iterdir()) == []  # and nothing left once it failed
    monkeypatch.setattr(targets.shutil, "copyfileobj", real_copy)

    result = runner.run_backup(factory, FolderTarget(folder), NOW, sources=live, recipient=recipient)
    assert result.ok is True
    [archive_file] = folder.iterdir()
    assert archive_file.name == "keevah-backup-20261026T023000Z.tar.gz.age"
    assert stat.S_IMODE(archive_file.stat().st_mode) == 0o600
    assert archive_file.stat().st_size == result.size_bytes

    missing = tmp_path / "nas"  # e.g. a NAS that isn't mounted: never quietly made on the local disk
    result = runner.run_backup(factory, FolderTarget(missing), NOW, sources=live, recipient=recipient)
    assert result.ok is False and "doesn't exist" in result.detail
    assert not missing.exists()


def test_a_folder_keevah_isnt_allowed_into_says_so_not_that_it_is_missing(tmp_path, monkeypatch):
    """e.g. /home/techadmin/Backups: Ubuntu keeps home folders private, so the service user can't even look."""
    from pathlib import Path

    from backend.services.backup import targets
    from backend.services.backup.targets import LocationUnreachable
    home = tmp_path / "home" / "techadmin" / "Backups"
    home.mkdir(parents=True)
    real_stat = Path.stat

    def closed(self, *a, **kw):
        if self == home:
            raise PermissionError(13, "Permission denied")
        return real_stat(self, *a, **kw)

    monkeypatch.setattr(Path, "stat", closed)
    monkeypatch.setattr(targets, "_service_user", lambda: "keevah")
    with pytest.raises(LocationUnreachable) as caught:
        FolderTarget(home).free_bytes()
    message = str(caught.value)
    assert "isn't allowed into" in message and "doesn't exist" not in message
    assert "/var/backups/keevah" in message and "sudo chown keevah:keevah" in message


def test_a_folder_keevah_cant_write_to_says_whose_it_should_be(tmp_path, monkeypatch):
    from backend.services.backup import targets
    from backend.services.backup.targets import LocationUnreachable
    folder = tmp_path / "backups"
    folder.mkdir()
    monkeypatch.setattr(targets.os, "access", lambda *a, **kw: False)
    monkeypatch.setattr(targets, "_service_user", lambda: "keevah")
    with pytest.raises(LocationUnreachable, match=f"can't write to the backup folder {folder}.*sudo chown keevah:keevah"):
        FolderTarget(folder).free_bytes()


def test_a_file_is_not_a_backup_folder(tmp_path):
    from backend.services.backup.targets import LocationUnreachable
    file = tmp_path / "backups"
    file.write_text("x")
    with pytest.raises(LocationUnreachable, match="is a file, not a folder"):
        FolderTarget(file).free_bytes()


def leftovers(live, folder, tmp_path) -> dict:
    """What a backup killed half way leaves (plain copies beside the database, a .part in the backup folder), two
    hours old; the same, fresh (a run still going); and things that only look like them."""
    two_hours_ago = time.time() - 2 * 3600

    def aged(path, when=two_hours_ago):
        for p in [*path.rglob("*"), path] if path.is_dir() and not path.is_symlink() else [path]:
            os.utime(p, (when, when), follow_symlinks=False)
        return path

    def staging(name):
        path = live.database.parent / name
        (path / "content").mkdir(parents=True)
        (path / "content" / "database.db").write_bytes(b"SQLite format 3 plain copy")
        return path

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("not a backup's")
    link = live.database.parent / ".keevah-backup-link1234"
    link.symlink_to(outside, target_is_directory=True)
    (live.database.parent / ".keevah-backup-file1234").write_text("a file, not a staging folder")
    for name in ("keevah-backup-20261019T023000Z.tar.gz.age.part", "keevah-backup-20261020T023000Z.tar.gz.age.part",
                 "notes.part", "keevah-backup-manual.tar.gz.age.part"):
        (folder / name).write_bytes(b"half an archive")
    return {
        "stale": [aged(staging(".keevah-backup-ab12cd34")),
                  aged(folder / "keevah-backup-20261019T023000Z.tar.gz.age.part")],
        "kept": [staging(".keevah-backup-fresh123"), folder / "keevah-backup-20261020T023000Z.tar.gz.age.part",
                 aged(staging("keevah-backup-nodot123")), aged(staging(".keevah-backupx")),
                 aged(live.database.parent / ".keevah-backup-file1234"), aged(link),
                 aged(folder / "notes.part"), aged(folder / "keevah-backup-manual.tar.gz.age.part")],
        "outside": outside / "keep.txt",
    }


def test_stale_staging_and_part_files_are_removed_at_each_run(tmp_path, live, factory, folder, recipient):
    left = leftovers(live, folder, tmp_path)

    result = runner.run_backup(factory, FolderTarget(folder), NOW, sources=live, recipient=recipient)

    assert result.ok is True
    assert [p for p in left["stale"] if p.exists()] == []
    assert [p for p in left["kept"] if not (p.exists() or p.is_symlink())] == []
    assert left["outside"].read_text() == "not a backup's"  # a link named like staging is never followed
    assert [p.name for p in live.database.parent.iterdir()  # and this run's own staging is gone as well
            if p.name.startswith(".keevah-backup-") and p.is_dir() and not p.is_symlink()] == [".keevah-backup-fresh123"]


def test_stale_staging_and_part_files_are_removed_at_start_up(tmp_path, live, factory, configured):
    left = leftovers(live, configured, tmp_path)
    store_status(factory, at=(NOW - timedelta(hours=2)).isoformat(), ok=True, size_bytes=10, name=OLD_NAMES[0],
                 detail="Saved", last_success_at=(NOW - timedelta(hours=2)).isoformat())
    jobs = {j.name: j for j in runner.jobs(factory, sources=live, now=lambda: NOW)}

    jobs["backup_watch"].run()  # at start-up, with a recent backup: no new one, but the leftovers go

    assert FolderTarget(configured).list() == []
    assert [p for p in left["stale"] if p.exists()] == []
    assert [p for p in left["kept"] if not (p.exists() or p.is_symlink())] == []


def test_damaged_database_fails_the_backup(tmp_path, live, factory, folder, recipient):
    con = sqlite3.connect(live.database)
    con.execute("CREATE INDEX notes_body ON notes (body)")
    con.execute("PRAGMA writable_schema=ON")  # the index now claims to cover another column: it no longer matches
    con.execute("UPDATE sqlite_master SET sql='CREATE INDEX notes_body ON notes (id)' WHERE name='notes_body'")
    con.commit()
    con.close()

    result = runner.run_backup(factory, FolderTarget(folder), NOW, sources=live, recipient=recipient)

    assert result.ok is False and "integrity check" in result.detail
    assert list(folder.iterdir()) == []  # a copy that fails its check is never kept as a backup
    assert [p.name for p in live.root.iterdir() if p.name.startswith(".keevah-backup-")] == []  # staging gone


def test_failure_opens_backup_incident_and_audits(tmp_path, live, factory, db, configured, recipient,
                                                  alert_engine, outbox, super_admin):
    class FullDisk:
        def put(self, name, source):
            raise BackupError("Couldn't write to the backup folder: No space left on device")

        def list(self):
            return []

        def get(self, name, dest):
            raise AssertionError

        def delete(self, name):
            raise AssertionError

    result = runner.run_backup(factory, FullDisk(), NOW, sources=live, recipient=recipient,
                               trigger="requested", requested_by=super_admin.id)

    assert result.ok is False and "No space left on device" in result.detail
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "backup.failed")).all()
    assert event.outcome == "failure" and event.actor_id == super_admin.id and event.tenant_id is None
    assert "No space left on device" in event.details["detail"] and event.details["trigger"] == "requested"
    assert status_row(db)["ok"] is False

    runner.check_health(factory, NOW + timedelta(hours=1))  # the hourly check still sees the failed run

    [incident] = db.scalars(select(Incident).where(Incident.closed_at.is_(None))).all()
    assert (incident.key, incident.tenant_id, incident.title) == ("backup", None, "Backup failed")
    assert "No space left on device" in incident.detail
    assert outbox.subjects == ["Keevah: Critical · Backup failed"]


def test_no_success_in_26_hours_opens_incident_and_a_good_run_closes_it(live, factory, db, configured, recipient,
                                                                        alert_engine, outbox, clock):
    store_status(factory, at=(NOW - timedelta(hours=27)).isoformat(), ok=True, size_bytes=10, name=OLD_NAMES[0],
                 detail="Saved", last_success_at=(NOW - timedelta(hours=27)).isoformat())

    runner.check_health(factory, NOW)
    runner.check_health(factory, NOW + timedelta(hours=1))
    [incident] = db.scalars(select(Incident)).all()
    assert incident.title == "No backup in 26 hours" and incident.closed_at is None

    assert runner.run_backup(factory, None, NOW + timedelta(hours=1), sources=live).ok is True
    runner.check_health(factory, NOW + timedelta(hours=2))
    db.expire_all()
    assert db.get(Incident, incident.id).closed_at is not None
    clock.advance(minutes=15)  # "Resolved" goes once backups have been good for 15 minutes, as the next check shows
    runner.check_health(factory, NOW + timedelta(hours=3))
    assert outbox.subjects == ["Keevah: Critical · No backup in 26 hours", "Keevah: Resolved · No backup in 26 hours"]


def test_not_set_up_opens_incident_in_production_only(factory, db, monkeypatch, alert_engine, super_admin_client):
    monkeypatch.setattr(settings, "backup_dir", "")
    monkeypatch.setattr(settings, "backup_age_recipient", "")

    monkeypatch.setattr(settings, "environment", "development")
    runner.check_health(factory, NOW)
    runner.check_health(factory, NOW + timedelta(hours=1))
    assert db.scalars(select(Incident)).all() == []
    body = super_admin_client.get("/api/system/backups").json()
    assert body["configured"] is False and body["next_run_at"] is None and body["copies"] == 0

    monkeypatch.setattr(settings, "environment", "production")
    runner.check_health(factory, NOW + timedelta(hours=2))
    runner.check_health(factory, NOW + timedelta(hours=3))
    [incident] = db.scalars(select(Incident)).all()
    assert (incident.key, incident.title, incident.closed_at) == ("backup", "Backups aren't set up", None)


def test_startup_backup_when_last_success_old(live, factory, configured):
    target = FolderTarget(configured)
    store_status(factory, at=(NOW - timedelta(hours=27)).isoformat(), ok=True, size_bytes=10, name=OLD_NAMES[0],
                 detail="Saved", last_success_at=(NOW - timedelta(hours=27)).isoformat())

    clock = [NOW]
    jobs = {j.name: j for j in runner.jobs(factory, sources=live, now=lambda: clock[0])}
    assert jobs["backup_nightly"].next_after(datetime(2026, 10, 26)) == datetime(2026, 10, 26, 2, 30)  # BACKUP_TIME
    assert jobs["backup_watch"].every == timedelta(hours=1)
    jobs["backup_watch"].run()  # its first run, at start-up: the last success is 27 hours old
    assert target.list() == ["keevah-backup-20261026T023000Z.tar.gz.age"]

    clock[0] = NOW + timedelta(hours=1)
    store_status(factory, at=(NOW - timedelta(hours=27)).isoformat(), ok=True, size_bytes=10, name=OLD_NAMES[0],
                 detail="Saved", last_success_at=(NOW - timedelta(hours=27)).isoformat())
    jobs["backup_watch"].run()  # an hour on it only checks, even with the last success still old
    assert len(target.list()) == 1

    later = NOW + timedelta(minutes=5)
    store_status(factory, at=(later - timedelta(hours=2)).isoformat(), ok=True, size_bytes=10, name=OLD_NAMES[0],
                 detail="Saved", last_success_at=(later - timedelta(hours=2)).isoformat())
    restarted = {j.name: j for j in runner.jobs(factory, sources=live, now=lambda: later)}
    restarted["backup_watch"].run()  # a restart soon after a good backup doesn't make another
    assert len(target.list()) == 1


def test_lifespan_registers_backup_jobs(engine, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main
    from backend.services.scheduler import Scheduler

    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")

    async def no_run() -> bool:  # registration only
        return True

    monkeypatch.setattr(sched, "start", no_run)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    with TestClient(main.create_app()):
        pass
    jobs = {j.name: j for j in sched.jobs}
    assert jobs["backup_nightly"].next_after(datetime(2026, 10, 26)) == datetime(2026, 10, 26, 2, 30)
    assert jobs["backup_watch"].every == timedelta(hours=1)


# ------------------------------------------------------------------ routes


def test_backup_route_super_admin_only_and_rate_limited(configured, super_admin, super_admin_client, admin_client,
                                                        viewer_client, client, db, monkeypatch):
    requested = []
    monkeypatch.setattr(runner, "requested_backup", lambda user_id, manual=None: requested.append(user_id))

    for other in (admin_client, viewer_client):
        assert other.get("/api/system/backups").status_code == 403
        assert other.post("/api/system/backups/run", headers=H).status_code == 403
    assert client.get("/api/system/backups").status_code == 401
    assert requested == []

    body = super_admin_client.get("/api/system/backups").json()
    next_run = datetime.fromisoformat(body.pop("next_run_at"))
    assert body == {"configured": True, "last": None, "running": None, "keep": 14, "keep_days": None, "copies": 0,
                    "location": f"the backup folder {configured}", "source": "server", "copy": None,
                    "schedule": {"every": "day", "at": "02:30", "weekday": 0, "monthday": 1, "time_zone": ""}}
    now = datetime.now(UTC).replace(tzinfo=None)
    assert now < next_run <= now + timedelta(days=1)

    assert super_admin_client.post("/api/system/backups/run", headers=H).status_code == 202
    assert requested == [super_admin.id]
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "backup.run_requested")).all()
    assert event.actor_id == super_admin.id and event.tenant_id is None

    assert super_admin_client.post("/api/system/backups/run", headers=H).status_code == 429  # one per 10 minutes
    assert requested == [super_admin.id]


def test_a_refused_back_up_now_does_not_use_up_the_slot(configured, super_admin_client, monkeypatch):
    requested = []
    monkeypatch.setattr(runner, "requested_backup", lambda user_id, manual=None: requested.append(user_id))
    url = "/api/system/backups/run"

    monkeypatch.setattr(runner, "is_running", lambda: True)
    for _ in range(2):  # refused while one runs, however often it's pressed
        assert super_admin_client.post(url, headers=H).status_code == 409
    monkeypatch.setattr(runner, "is_running", lambda: False)
    monkeypatch.setattr(settings, "backup_dir", "")
    assert super_admin_client.post(url, headers=H).status_code == 409  # not set up: refused too
    monkeypatch.setattr(settings, "backup_dir", str(configured))

    assert super_admin_client.post(url, headers=H).status_code == 202  # the slot was still free
    assert requested != []
    resp = super_admin_client.post(url, headers=H)
    assert resp.status_code == 429 and int(resp.headers["Retry-After"]) > 0


def test_backups_status_shows_the_last_run_and_copies(live, factory, configured, super_admin_client):
    result = runner.run_backup(factory, None, NOW, sources=live)

    body = super_admin_client.get("/api/system/backups").json()

    assert body["configured"] is True and body["copies"] == 1 and body["keep"] == 14
    last = body["last"]
    assert {k: last[k] for k in ("at", "ok", "size_bytes", "detail")} == {
        "at": "2026-10-26T02:30:00", "ok": True, "size_bytes": result.size_bytes, "detail": result.detail}
    assert last["sha256"] == result.sha256 and last["trigger"] == "nightly" and last["download"] is None


# ------------------------------------------------------------------ free space before writing


def fake_free(monkeypatch, free_by_dir: dict, default=10**15, total=10**15):
    """shutil.disk_usage reporting `free_by_dir[path]` bytes free for a path inside that folder."""
    import collections
    import shutil as real_shutil

    usage = collections.namedtuple("usage", "total used free")

    def disk_usage(path):
        for folder, free in free_by_dir.items():
            if str(path).startswith(str(folder)):
                return usage(total, 0, free)
        return usage(total, 0, default)

    monkeypatch.setattr(real_shutil, "disk_usage", disk_usage)


@pytest.mark.parametrize("which", ["staging", "target"])
def test_backup_without_room_fails_plainly_and_leaves_nothing(live, factory, db, folder, recipient, monkeypatch,
                                                              which):
    where = live.root if which == "staging" else folder
    fake_free(monkeypatch, {where: 1024})  # 1 KB free

    result = runner.run_backup(factory, FolderTarget(folder), NOW, sources=live, recipient=recipient)

    assert result.ok is False and "enough free space" in result.detail
    assert ("backup folder" if which == "target" else "beside the database") in result.detail
    assert list(folder.iterdir()) == []  # no archive and no .part
    assert [p.name for p in live.root.iterdir() if p.name.startswith(".keevah-backup-")] == []
    assert status_row(db)["ok"] is False  # the usual failure path: status, audit and alert
    assert len(db.scalars(select(AuditEvent).where(AuditEvent.action == "backup.failed")).all()) == 1


def test_backup_with_room_still_works(live, factory, folder, recipient, monkeypatch):
    fake_free(monkeypatch, {}, default=10**12)

    assert runner.run_backup(factory, FolderTarget(folder), NOW, sources=live, recipient=recipient).ok is True


def test_a_disk_that_reports_no_size_is_not_checked(live, factory, folder, recipient, monkeypatch):
    """Some network and FUSE mounts report 0 total and 0 free: "can't tell", never "full"."""
    monkeypatch.setattr(runner, "_unmeasured_logged", set())
    fake_free(monkeypatch, {}, default=0, total=0)

    for _ in range(2):
        assert runner.run_backup(factory, FolderTarget(folder), NOW + timedelta(minutes=_), sources=live,
                                 recipient=recipient).ok is True


def test_on_one_disk_the_larger_need_counts_not_the_sum(live, factory, folder, recipient, monkeypatch):
    data = runner._data_size(live)
    margin = max(runner.SPACE_MARGIN, data // 10)
    fake_free(monkeypatch, {}, default=2 * data + margin + 10)  # holds the larger need, not both added up

    assert runner.run_backup(factory, FolderTarget(folder), NOW, sources=live, recipient=recipient).ok is True


def test_the_backup_folder_is_named_when_it_is_short_of_room(live, factory, folder, recipient, monkeypatch):
    fake_free(monkeypatch, {folder: 1024})

    result = runner.run_backup(factory, FolderTarget(folder), NOW, sources=live, recipient=recipient)

    assert result.ok is False and f"in the backup folder ({folder})" in result.detail


def test_a_recordings_folder_named_with_a_non_ascii_digit_is_never_an_organisation(tmp_path):
    """"²".isdigit() is True, but it is no organisation's id (int() refuses it): it is passed over, never a crash."""
    folder = tmp_path / "recordings"
    odd = folder / "\u00b2"
    odd.mkdir(parents=True)
    (odd / "x.opus.enc").write_bytes(b"x")
    assert archive._recording_kept(odd / "x.opus.enc", folder, {2}) is False
    (folder / "2").mkdir()
    parts = restore_backup._recordings_per_organisation([("recordings", folder, tmp_path / "live")])
    assert [org.name for _, org, _ in parts] == ["2"]
