"""Call recording (#32), task 6: recordings go when their time is up, when their call goes, and with their
organisation; System health shows their storage; backups hold them unless the organisation leaves them out."""
import json
import os
import shutil
import sqlite3
import tarfile
import time
from collections import namedtuple
from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from backend.config import settings
from backend.models import CallLog
from backend.services import call_recording, caller_data, org_erasure, retention
from backend.services.backup import archive
from tests.conftest import make_call_log, make_tenant
from tests.test_backup import make_install

NOW = datetime(2026, 12, 17, 12, 0)
Usage = namedtuple("Usage", "total used free")


@pytest.fixture(autouse=True)
def _own_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "recordings_dir", str(tmp_path / "recordings"))


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def recorded_call(db, tenant, days_old: float, **fields) -> CallLog:
    name = call_recording.save(tenant.id, b"OggS fake opus")
    return make_call_log(db, tenant, started_at=NOW - timedelta(days=days_old), recording_name=name,
                         recording_seconds=12, recording_note=fields.pop("recording_note", None), **fields)


def on_disk(tenant, call) -> bool:
    return call_recording.path(tenant.id, call.recording_name).is_file()


# ------------------------------------------------------------------ the recordings' own retention


def test_a_recording_past_its_keep_days_is_deleted_and_the_call_log_stays(db, factory, tenant):
    tenant.call_recording_keep_days = 30
    db.commit()
    old = recorded_call(db, tenant, 31, recording_note="too long")
    recent = recorded_call(db, tenant, 29)
    old_name = old.recording_name

    assert call_recording.purge_expired(factory, now=NOW) == 1

    db.expire_all()
    assert not call_recording.path(tenant.id, old_name).exists()
    kept = db.get(CallLog, old.id)
    assert (kept.recording_name, kept.recording_seconds, kept.recording_note) == (None, None, None)
    assert on_disk(tenant, db.get(CallLog, recent.id))
    assert call_recording.purge_expired(factory, now=NOW) == 0  # idempotent


def test_kept_until_deleted_deletes_nothing(db, factory, tenant):
    assert tenant.call_recording_keep_days is None
    call = recorded_call(db, tenant, 3000)
    assert call_recording.purge_expired(factory, now=NOW) == 0
    assert on_disk(tenant, call)


def test_each_organisation_keeps_recordings_for_its_own_period(db, factory, tenant):
    tenant.call_recording_keep_days = 30
    yearly = make_tenant(db, "Keeps a year", "yearly")
    yearly.call_recording_keep_days = 365
    db.commit()
    mine, theirs = recorded_call(db, tenant, 100), recorded_call(db, yearly, 100)

    assert call_recording.purge_expired(factory, now=NOW) == 1
    db.expire_all()
    assert db.get(CallLog, mine.id).recording_name is None
    assert on_disk(yearly, db.get(CallLog, theirs.id))


def test_a_long_backlog_is_deleted_in_batches(db, factory, tenant, monkeypatch):
    monkeypatch.setattr(call_recording, "BATCH_SIZE", 2)
    tenant.call_recording_keep_days = 30
    db.commit()
    calls = [recorded_call(db, tenant, 40 + i) for i in range(5)]
    assert call_recording.purge_expired(factory, now=NOW) == 5
    db.expire_all()
    assert all(db.get(CallLog, c.id).recording_name is None for c in calls)
    assert call_recording.used_bytes(tenant.id) == 0


def test_a_file_that_cant_be_deleted_keeps_its_link_and_is_tried_again_next_run(db, factory, tenant, monkeypatch,
                                                                                    caplog):
    tenant.call_recording_keep_days = 30
    db.commit()
    stuck, fine = recorded_call(db, tenant, 40), recorded_call(db, tenant, 41)
    real_unlink = type(call_recording.path(tenant.id, stuck.recording_name)).unlink
    stuck_path = call_recording.path(tenant.id, stuck.recording_name)

    def unlink(self, *args, **kwargs):
        if self == stuck_path:
            raise PermissionError(13, "Permission denied")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(type(stuck_path), "unlink", unlink)
    assert call_recording.purge_expired(factory, now=NOW) == 1  # one bad file doesn't stop the sweep
    db.expire_all()
    assert db.get(CallLog, stuck.id).recording_name == stuck_path.name.removesuffix(".opus.enc")
    assert db.get(CallLog, fine.id).recording_name is None
    assert "Couldn't delete" in caplog.text

    monkeypatch.setattr(type(stuck_path), "unlink", real_unlink)
    assert call_recording.purge_expired(factory, now=NOW) == 1
    assert not stuck_path.exists()


@pytest.mark.parametrize("database", ["empty", "mismatched"])
def test_a_wrong_database_never_costs_a_recording_and_only_old_part_files_go(db, factory, tenant, database):
    """The job runs at start-up: started once against an empty or another database, it must leave every recording
    alone, linked or not, of an organisation it knows or not. Only a half-written .part a day old goes."""
    from backend.database import Base, get_engine

    day_old = time.time() - 2 * 86400
    unlinked = call_recording.path(tenant.id, call_recording.save(tenant.id, b"no call log names it"))
    gone_org = call_recording.folder(tenant.id + 1000)
    gone_org.mkdir(parents=True)
    (gone_org / f"{'ab' * 32}.opus.enc").write_bytes(b"an organisation this database doesn't have")
    old_part = call_recording.folder(tenant.id) / f"{'cd' * 32}.part"
    old_part.write_bytes(b"half written")
    new_part = call_recording.folder(tenant.id) / f"{'ef' * 32}.part"
    new_part.write_bytes(b"being written now")
    for path in (unlinked, gone_org / f"{'ab' * 32}.opus.enc", gone_org, old_part):
        os.utime(path, (day_old, day_old))
    if database == "empty":
        other = get_engine("sqlite://")
        Base.metadata.create_all(other)
        factory = sessionmaker(bind=other)
    else:
        tenant.call_recording_keep_days = 30
        db.commit()
        make_call_log(db, tenant, started_at=NOW - timedelta(days=400))  # old, but links no file

    assert call_recording.purge_expired(factory, now=NOW) == 0

    assert unlinked.is_file() and (gone_org / f"{'ab' * 32}.opus.enc").is_file()
    assert not old_part.exists() and new_part.is_file()


# ------------------------------------------------------------------ whenever a call log goes, its recording goes


def test_data_retention_deleting_an_old_call_deletes_its_recording(db, tenant):
    tenant.retention_days = 30
    db.commit()
    old = recorded_call(db, tenant, 31)
    path = call_recording.path(tenant.id, old.recording_name)

    assert retention.purge_expired(db, now=NOW) == {tenant.id: 1}
    assert not path.exists()


def test_erasing_a_caller_deletes_their_calls_recordings(db, tenant):
    theirs = recorded_call(db, tenant, 1, caller_id="+15550001111")
    other = recorded_call(db, tenant, 1, caller_id="+15550002222")
    theirs_path = call_recording.path(tenant.id, theirs.recording_name)

    caller = caller_data.find_caller(db, tenant, "+1 555 000 1111")
    caller_data.erase(caller)
    assert theirs_path.exists()  # files go only once the rows are gone
    db.commit()
    for step in caller.after_commit:
        step()

    assert not theirs_path.exists()
    assert on_disk(tenant, other)


def test_clearing_an_organisations_history_deletes_its_recordings(db, tenant, super_admin):
    call = recorded_call(db, tenant, 1)
    path = call_recording.path(tenant.id, call.recording_name)
    org_erasure.clear_history(db, tenant, super_admin)
    assert not path.exists()


def test_removing_an_organisation_removes_its_whole_recordings_folder(db, tenant, super_admin):
    other = make_tenant(db, "Other", "other")
    recorded_call(db, tenant, 1)
    kept = recorded_call(db, other, 1)
    tenant.is_active = False
    db.commit()

    org_erasure.remove(db, tenant, super_admin)

    assert not call_recording.folder(tenant.id).exists()
    assert on_disk(other, kept)


# ------------------------------------------------------------------ backups


def _with_recordings(root, sources, in_backups: dict[int, bool]) -> archive.Sources:
    con = sqlite3.connect(sources.database)
    con.execute("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name TEXT, call_recording_in_backups BOOLEAN)")
    con.executemany("INSERT INTO tenants VALUES (?, ?, ?)",
                    [(tid, f"Org {tid}", int(keep)) for tid, keep in in_backups.items()])
    con.commit()
    con.close()
    folder = root / "data" / "recordings"
    for tid in in_backups:
        (folder / str(tid)).mkdir(parents=True)
        (folder / str(tid) / f"{'ab' * 32}.opus.enc").write_bytes(b"sealed recording")
    return archive.Sources(root=root, database=sources.database, env_file=sources.env_file,
                           knowledge=sources.knowledge, failed_ingest=sources.failed_ingest, recordings=folder)


def _members(plain) -> tuple[list[str], dict]:
    with tarfile.open(plain) as tar:
        manifest = json.loads(tar.extractfile("manifest.json").read())
        return sorted(n for n in tar.getnames() if n.startswith("recordings/")), manifest


@pytest.mark.parametrize("keep", [True, False])
def test_an_organisations_backup_holds_its_recordings_only_when_it_says_so(tmp_path, keep):
    root = tmp_path / "live"
    root.mkdir()
    sources = _with_recordings(root, make_install(root), {1: keep, 2: True})
    staging = tmp_path / "staging"
    staging.mkdir()
    plain = archive.build_organisation(staging, archive.Organisation(1, "Org 1", "org1"), sources=sources)
    names, _ = _members(plain)
    assert names == ([f"recordings/1/{'ab' * 32}.opus.enc"] if keep else [])


def test_a_full_backup_holds_the_recordings_of_each_organisation_that_says_so(tmp_path):
    root = tmp_path / "live"
    root.mkdir()
    sources = _with_recordings(root, make_install(root), {1: True, 2: False, 3: True})
    staging = tmp_path / "staging"
    staging.mkdir()
    plain = archive.build(staging, sources=sources)
    names, manifest = _members(plain)
    assert names == [f"recordings/{tid}/{'ab' * 32}.opus.enc" for tid in (1, 3)]
    assert manifest["paths"]["recordings"] == "data/recordings"
    checked = tmp_path / "checked"
    archive.read_verified(plain, checked)  # a restore accepts it, and puts it back where path() looks
    assert (checked / "recordings" / "1" / f"{'ab' * 32}.opus.enc").read_bytes() == b"sealed recording"


@pytest.mark.parametrize("entry", ["recordings/../database.db", "recordings", "recordings/1/identity/x"])
def test_restore_refuses_unsafe_recording_names(entry):
    assert not archive._allowed(entry)


def test_restore_accepts_recordings_member():
    assert archive._allowed(f"recordings/1/{'ab' * 32}.opus.enc")


def test_a_restore_puts_recordings_back_where_the_recordings_folder_is(tmp_path):
    from scripts import restore_backup
    from tests.test_backup import NoStdin, restored_root

    root = tmp_path / "live"
    root.mkdir()
    sources = _with_recordings(root, make_install(root), {1: True})
    plain = archive.build(_staging(tmp_path), sources=sources)
    target = restored_root(tmp_path)

    code = restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(target)], stdin=NoStdin())

    assert code == 0
    assert (target / "data" / "recordings" / "1" / f"{'ab' * 32}.opus.enc").read_bytes() == b"sealed recording"


def test_a_restore_replaces_included_organisations_recordings_and_leaves_the_others_in_place(tmp_path):
    from scripts import restore_backup
    from tests.test_backup import NoStdin, restored_root

    root = tmp_path / "live"
    root.mkdir()
    sources = _with_recordings(root, make_install(root), {1: True, 2: False})
    plain = archive.build(_staging(tmp_path), sources=sources)
    target = restored_root(tmp_path)
    live = target / "data" / "recordings"
    for tid in (1, 2):
        (live / str(tid)).mkdir(parents=True)
        (live / str(tid) / f"{'cd' * 32}.opus.enc").write_bytes(b"live recording %d" % tid)

    code = restore_backup.main([str(plain), "--decrypted", "--apply", "--root", str(target)], stdin=NoStdin())

    assert code == 0
    # In the backup: replaced, its live folder set aside beside it.
    assert sorted(p.name for p in (live / "1").iterdir()) == [f"{'ab' * 32}.opus.enc"]
    (aside,) = live.glob("1.before-restore-*")
    assert (aside / f"{'cd' * 32}.opus.enc").read_bytes() == b"live recording 1"
    # Left out of backups: its live folder untouched, where retention and erasure find it.
    assert sorted(p.name for p in (live / "2").iterdir()) == [f"{'cd' * 32}.opus.enc"]
    assert not list(live.glob("2.before-restore-*"))
    assert not list(live.parent.glob("recordings.before-restore-*"))  # the recordings folder itself never moves


def test_moving_to_another_server_moves_recordings_to_its_key(tmp_path, monkeypatch):
    import dataclasses
    import io

    from cryptography.fernet import Fernet
    from pyrage import x25519

    from scripts import restore_backup
    from tests.test_backup import key_file
    from tests.test_backup_dashboard import install_with_secrets, new_server

    old_key, new_key = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    (tmp_path / "live").mkdir()
    sources = install_with_secrets(tmp_path / "live", old_key)
    con = sqlite3.connect(sources.database)
    con.execute("ALTER TABLE tenants ADD COLUMN call_recording_in_backups BOOLEAN NOT NULL DEFAULT 1")
    con.commit()
    con.close()
    recordings = tmp_path / "live" / "data" / "recordings"
    (recordings / "1").mkdir(parents=True)
    (recordings / "1" / f"{'ab' * 32}.opus.enc").write_bytes(Fernet(old_key.encode()).encrypt(b"OggS audio"))
    sources = dataclasses.replace(sources, recordings=recordings)
    monkeypatch.setattr(settings, "db_encrypt_key", old_key)
    age = x25519.Identity.generate()
    recipient = str(age.to_public())
    sealed = archive.encrypt(archive.build(_staging(tmp_path), sources=sources, recipient_text=recipient), recipient)
    root = new_server(tmp_path / "new", new_key)

    code = restore_backup.main([str(sealed), "--apply", "--root", str(root)], stdin=io.StringIO(key_file(age)))

    assert code == 0
    moved = (root / "data" / "recordings" / "1" / f"{'ab' * 32}.opus.enc").read_bytes()
    assert Fernet(new_key.encode()).decrypt(moved) == b"OggS audio"


def _staging(tmp_path):
    staging = tmp_path / "staging"
    staging.mkdir()
    return staging


# ------------------------------------------------------------------ storage


def test_storage_status_reports_used_bytes_and_low_space(tenant, monkeypatch):
    call_recording.save(tenant.id, b"x" * 100)
    used = call_recording.used_bytes()
    assert used > 100
    monkeypatch.setattr(shutil, "disk_usage", lambda _: Usage(1000 * 2**30, 970 * 2**30, 30 * 2**30))
    assert call_recording.storage_status() == {"used_bytes": used, "free_bytes": 30 * 2**30, "low": True}
    monkeypatch.setattr(shutil, "disk_usage", lambda _: Usage(1000 * 2**30, 500 * 2**30, 500 * 2**30))
    assert call_recording.storage_status()["low"] is False
    monkeypatch.setattr(shutil, "disk_usage", lambda _: Usage(20 * 2**30, 16 * 2**30, 4 * 2**30))
    assert call_recording.storage_status()["low"] is True  # 20 percent free, but under 5 GB


def test_system_health_shows_recordings_storage_only_when_recording_is_on(super_admin_client, db, tenant,
                                                                         monkeypatch):
    def names():
        return {c["name"] for c in super_admin_client.get("/api/system/status").json()["checks"]}

    assert "recordings_storage" not in names()
    tenant.call_recording_enabled = True
    db.commit()
    monkeypatch.setattr(shutil, "disk_usage", lambda _: Usage(1000 * 2**30, 970 * 2**30, 30 * 2**30))
    body = super_admin_client.get("/api/system/status").json()
    check = next(c for c in body["checks"] if c["name"] == "recordings_storage")
    assert check["status"] == "warning"


def test_the_dashboards_platform_status_shows_the_storage_line_while_recording_is_on(super_admin_client, db, tenant,
                                                                                     monkeypatch):
    def items():
        body = super_admin_client.get("/api/dashboard/status").json()
        return {item["name"]: item for item in body["items"]}

    assert "recordings_storage" not in items()
    tenant.call_recording_enabled = True
    db.commit()
    monkeypatch.setattr(shutil, "disk_usage", lambda _: Usage(1000 * 2**30, 500 * 2**30, 500 * 2**30))
    line = items()["recordings_storage"]
    assert line["status"] == "ok" and "used" in line["detail"] and "free" in line["detail"]


def test_the_storage_size_is_read_again_only_after_a_few_minutes(tenant, monkeypatch):
    walks = []
    monkeypatch.setattr(call_recording, "used_bytes", lambda tenant_id=None: walks.append(1) or 42)
    clock = [1000.0]
    monkeypatch.setattr(call_recording.time, "monotonic", lambda: clock[0])
    call_recording._used_cache.clear()
    assert call_recording.storage_status()["used_bytes"] == 42
    call_recording.storage_status()
    assert len(walks) == 1
    clock[0] += call_recording.USED_TTL_SECONDS
    call_recording.storage_status()
    assert len(walks) == 2


# ------------------------------------------------------------------ the scheduler


def test_recording_retention_runs_daily_through_the_scheduler(engine, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import main
    from tests.test_scheduler import Clock, make

    sched = make(engine, tmp_path, Clock(datetime(2026, 12, 17, 9, 0, 0)))
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(main.monitors, "jobs", lambda *_: [])
    with TestClient(main.create_app()):
        pass
    (job,) = [j for j in sched.jobs if j.name == "recording_retention"]
    assert job.every == timedelta(days=1)
