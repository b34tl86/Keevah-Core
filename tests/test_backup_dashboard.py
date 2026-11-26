"""Backups from the dashboard: settings (location, schedule, retention, who's told), the SMB and S3 targets, the list,
copying to a new location, server identity, moving to another server, and restoring from the dashboard.

As in test_backup.py, everything runs on a fake installation in a temporary folder. S3 is moto's stand-in; SMB is a
fake client over a local folder (smbprotocol's own behaviour isn't tested here).
"""
import io
import json
import os
import sqlite3
from collections import namedtuple
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from pyrage import x25519
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.config import settings
from backend.models import AuditEvent, Incident, SystemSetting
from backend.services import identity, licence
from backend.services.backup import archive, options, rekey, restore, runner
from backend.services.backup.targets import (
    FolderTarget,
    LocationUnreachable,
    S3Target,
    SmbTarget,
    archive_name,
)
from backend.services.crypto import encrypt_value
from backend.services.scheduler import Job, Scheduler
from scripts import restore_backup
from tests.conftest import DEFAULT_PASSWORD
from tests.test_backup import (  # noqa: F401  (fixtures)
    NOW,
    alert_engine,
    clock,
    closed_port,
    configured,
    factory,
    folder,
    key_file,
    live,
    make_install,
    outbox,
    rows_in,
)

H = {"X-CSRF-Token": "test-csrf-token"}


@pytest.fixture
def age_identity():
    return x25519.Identity.generate()


@pytest.fixture
def recipient(age_identity) -> str:
    return str(age_identity.to_public())


# ------------------------------------------------------------------ the fake SMB client and moto


class FakeSmb:
    """smbclient's functions over a local folder: \\\\server\\share\\a\\b is <root>/share/a/b."""
    Volume = namedtuple("Volume", "total_size caller_available_size actual_available_size")

    def __init__(self, root: Path, free: int = 10**12):
        self.root, self.free, self.down, self.calls = root, free, False, []

    def _local(self, path: str) -> Path:
        assert path.startswith("\\\\server\\")
        return self.root.joinpath(*path.split("\\")[3:])

    def _check(self, kwargs):
        self.calls.append(kwargs)
        if self.down:
            raise ConnectionError("[Errno 111] Connection refused")

    def makedirs(self, path, exist_ok=False, **kw):
        self._check(kw)
        self._local(path).mkdir(parents=True, exist_ok=exist_ok)

    def open_file(self, path, mode="rb", **kw):
        self._check(kw)
        return open(self._local(path), mode)

    def replace(self, src, dst, **kw):
        self._check(kw)
        os.replace(self._local(src), self._local(dst))

    def remove(self, path, **kw):
        self._check(kw)
        self._local(path).unlink()

    def scandir(self, path, **kw):
        self._check(kw)
        return list(os.scandir(self._local(path)))

    def stat_volume(self, path, **kw):
        self._check(kw)
        return self.Volume(10**13, self.free, self.free)


@pytest.fixture
def smb(tmp_path):
    (tmp_path / "smb" / "backups").mkdir(parents=True)
    return FakeSmb(tmp_path / "smb")


@pytest.fixture
def s3():
    from moto import mock_aws

    with mock_aws():
        import boto3

        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="keevah-backups")
        yield


def sealed_file(tmp_path, body=b"sealed archive") -> Path:
    path = tmp_path / "sealed.age"
    path.write_bytes(body)
    return path


# ------------------------------------------------------------------ targets


def test_smb_target_puts_lists_gets_and_deletes_only_its_own(tmp_path, smb):
    target = SmbTarget("server", "backups", "keevah/nightly", "backup-user", "s3cret", client=smb)
    names = [archive_name(NOW + timedelta(days=d)) for d in range(3)]
    for name in names:
        target.put(name, sealed_file(tmp_path))
    (tmp_path / "smb" / "backups" / "keevah" / "nightly" / "someone-elses.txt").write_text("not ours")

    assert target.list() == names
    assert [e.size for e in target.entries()] == [len(b"sealed archive")] * 3
    target.get(names[0], tmp_path / "back.age")
    assert (tmp_path / "back.age").read_bytes() == b"sealed archive"
    target.delete(names[0])
    assert target.list() == names[1:]
    assert (tmp_path / "smb" / "backups" / "keevah" / "nightly" / "someone-elses.txt").exists()
    assert not list((tmp_path / "smb").rglob("*.part"))
    assert all(c["username"] == "backup-user" and c["password"] == "s3cret" for c in smb.calls)
    assert target.probe() == 10**12 and not list((tmp_path / "smb").rglob(".keevah-probe-*"))


def test_smb_target_unreachable_is_reported_as_such(tmp_path, smb):
    smb.down = True
    target = SmbTarget("server", "backups", client=smb)
    with pytest.raises(LocationUnreachable, match=r"Couldn't open the share \\\\server\\backups"):
        target.probe()
    with pytest.raises(LocationUnreachable):
        target.list()


def test_s3_target_with_a_prefix(tmp_path, s3):
    target = S3Target("keevah-backups", "server-1/", "AKIAEXAMPLE", "secret", region="us-east-1")
    names = [archive_name(NOW + timedelta(days=d)) for d in range(2)]
    for name in names:
        target.put(name, sealed_file(tmp_path))
    other = S3Target("keevah-backups", "server-2", "AKIAEXAMPLE", "secret", region="us-east-1")
    other.put(archive_name(NOW), sealed_file(tmp_path))

    assert target.list() == names
    assert [e.size for e in target.entries()] == [14, 14]
    target.get(names[1], tmp_path / "back.age")
    assert (tmp_path / "back.age").read_bytes() == b"sealed archive"
    target.delete(names[0])
    assert target.list() == [names[1]] and other.list() == [archive_name(NOW)]
    assert target.probe() is None  # written and removed; a bucket has no free space to report
    assert target.list() == [names[1]]


def test_s3_target_missing_bucket_is_unreachable(s3):
    with pytest.raises(LocationUnreachable, match="bucket doesn't exist"):
        S3Target("no-such-bucket", "", "AKIAEXAMPLE", "secret", region="us-east-1").probe()


# ------------------------------------------------------------------ settings


def folder_settings(path, recipient_text, **extra) -> dict:
    body = {"location": {"kind": "folder", "path": str(path)}, "age_recipient": recipient_text,
            "schedule": {"every": "day", "at": "03:15", "weekday": 0, "monthday": 1, "time_zone": ""},
            "keep": {"by": "count", "count": 5, "days": 30}, "notify": {"to": [], "failures_only": True}}
    body.update(extra)
    return body


def test_settings_fall_back_to_env_then_save_from_the_dashboard(configured, recipient, super_admin_client, db,
                                                                 tmp_path):
    saved = super_admin_client.get("/api/system/backups/settings").json()
    assert saved["source"] == "server" and saved["configured"] is True
    assert saved["location"] == {"kind": "folder", "path": str(configured)}

    new_folder = tmp_path / "elsewhere"
    new_folder.mkdir(mode=0o700)
    resp = super_admin_client.put("/api/system/backups/settings", headers=H,
                                  json=folder_settings(new_folder, recipient))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["settings"]["source"] == "dashboard" and body["settings"]["keep"]["count"] == 5
    assert body["moved_from"] == {"location": f"the backup folder {configured}", "copies": 0}
    db.expire_all()
    assert runner.current_target(db).root == new_folder
    [event] = db.scalars(select(AuditEvent).where(AuditEvent.action == "backup.settings_changed")).all()
    assert event.details["after"]["location"]["path"] == str(new_folder)


def test_saving_a_location_that_fails_its_test_is_refused(recipient, super_admin_client, db, tmp_path):
    resp = super_admin_client.put("/api/system/backups/settings", headers=H,
                                  json=folder_settings(tmp_path / "missing", recipient))
    assert resp.status_code == 400
    assert "Test connection failed" in resp.text and "doesn't exist" in resp.text
    assert db.get(SystemSetting, options.KEY) is None


def test_secrets_are_stored_encrypted_never_returned_or_audited(recipient, super_admin_client, db, s3):
    location = {"kind": "s3", "endpoint": "", "region": "us-east-1", "bucket": "keevah-backups", "prefix": "k",
                "access_key_id": "AKIAEXAMPLE", "secret_access_key": "very-secret-key-123"}
    tested = super_admin_client.post("/api/system/backups/test-location", headers=H, json={"location": location})
    assert tested.json()["ok"] is True, tested.text
    resp = super_admin_client.put("/api/system/backups/settings", headers=H,
                                  json=folder_settings("/x", recipient, location=location))
    assert resp.status_code == 200, resp.text
    assert "very-secret-key-123" not in resp.text
    got = super_admin_client.get("/api/system/backups/settings")
    assert got.json()["location"]["has_secret_access_key"] is True and "very-secret" not in got.text
    stored = db.get(SystemSetting, options.KEY).value["location"]
    assert "very-secret-key-123" not in json.dumps(stored) and stored["secret_access_key_enc"]
    events = db.scalars(select(AuditEvent).where(AuditEvent.action.like("backup.%"))).all()
    assert {e.action for e in events} == {"backup.location_tested", "backup.settings_changed"}
    assert all("very-secret-key-123" not in json.dumps(e.details) for e in events)

    # Saved again without the secret: the saved one is kept.
    del location["secret_access_key"]
    again = super_admin_client.put("/api/system/backups/settings", headers=H,
                                   json=folder_settings("/x", recipient, location=location))
    assert again.status_code == 200 and again.json()["settings"]["location"]["has_secret_access_key"] is True


def test_validation_refuses_climbing_folders_and_unknown_zones(recipient, super_admin_client):
    smb = {"kind": "smb", "server": "nas.local", "share": "backups", "folder": "../etc", "username": "u",
           "password": "p"}
    assert super_admin_client.put("/api/system/backups/settings", headers=H,
                                  json=folder_settings("/x", recipient, location=smb)).status_code == 422
    body = folder_settings("/x", recipient)
    body["schedule"]["time_zone"] = "Mars/Olympus"
    assert super_admin_client.put("/api/system/backups/settings", headers=H, json=body).status_code == 422
    body = folder_settings("relative/path", recipient)
    assert super_admin_client.put("/api/system/backups/settings", headers=H, json=body).status_code == 422


def test_admins_cannot_see_or_change_backup_settings(admin_client, viewer_client):
    for other in (admin_client, viewer_client):
        assert other.get("/api/system/backups/settings").status_code == 403
        assert other.post("/api/system/backups/test-location", headers=H, json={}).status_code == 403


# ------------------------------------------------------------------ choosing a folder: each case, and Create folder (#24)


def folder_test(client, path) -> dict:
    resp = client.post("/api/system/backups/test-location", headers=H,
                       json={"location": {"kind": "folder", "path": str(path)}})
    assert resp.status_code == 200, resp.text
    return resp.json()


def create_folder(client, path):
    return client.post("/api/system/backups/create-folder", headers=H,
                       json={"location": {"kind": "folder", "path": str(path)}})


@pytest.fixture
def no_fstab(monkeypatch, tmp_path):
    from backend.services.backup import targets
    monkeypatch.setattr(targets, "FSTAB", tmp_path / "no-fstab")
    monkeypatch.setattr(targets, "MOUNTS", tmp_path / "no-mounts")


def fake_fstab(monkeypatch, tmp_path, listed: list[str], mounted: list[str]) -> None:
    from backend.services.backup import targets

    def line(path: str, options: str) -> str:
        return f"//nas/backups {path.replace(' ', chr(92) + '040')} cifs {options} 0 0\n"  # a space is \040

    (tmp_path / "fstab").write_text("# static file system information\nUUID=abc / ext4 defaults 0 1\n"
                                    + "".join(line(p, "credentials=/root/.nas") for p in listed))
    (tmp_path / "mounts").write_text("/dev/sda1 / ext4 rw 0 0\n" + "".join(line(p, "rw") for p in mounted))
    monkeypatch.setattr(targets, "FSTAB", tmp_path / "fstab")
    monkeypatch.setattr(targets, "MOUNTS", tmp_path / "mounts")


def created_events(db) -> list:
    return db.scalars(select(AuditEvent).where(AuditEvent.action == "backup.folder_created")).all()


def test_a_missing_folder_can_be_created_from_the_dashboard(super_admin_client, db, tmp_path, no_fstab):
    folder = tmp_path / "backups"
    result = folder_test(super_admin_client, folder)
    assert result["ok"] is False and result["code"] == "folder_missing" and result["can_create"] is True
    assert "doesn't exist" in result["detail"] and not folder.exists()  # testing never creates it

    resp = create_folder(super_admin_client, folder)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"created": True, "path": str(folder)}
    assert folder.is_dir()
    if os.name != "nt":
        assert (folder.stat().st_mode & 0o777) == 0o700
        assert folder.stat().st_uid == os.geteuid()  # the user Keevah runs as
    [event] = created_events(db)
    assert event.details == {"path": str(folder)}

    again = folder_test(super_admin_client, folder)
    assert again["ok"] is True and again["warning"] is None
    # Pressed twice: nothing to do, nothing more in the audit log.
    assert create_folder(super_admin_client, folder).json()["created"] is False
    assert len(created_events(db)) == 1


def test_create_folder_ignores_a_wide_umask(super_admin_client, tmp_path, no_fstab):
    if os.name == "nt":
        pytest.skip("no mode bits on Windows")
    old = os.umask(0)
    try:
        assert create_folder(super_admin_client, tmp_path / "backups").status_code == 200
    finally:
        os.umask(old)
    assert ((tmp_path / "backups").stat().st_mode & 0o777) == 0o700


def test_create_folder_makes_only_the_last_part(super_admin_client, db, tmp_path, no_fstab):
    folder = tmp_path / "missing" / "backups"
    result = folder_test(super_admin_client, folder)
    assert result["code"] == "parent_missing" and result["can_create"] is False
    assert "sudo mkdir -p" in result["detail"]
    resp = create_folder(super_admin_client, folder)
    assert resp.status_code == 409 and not (tmp_path / "missing").exists()
    assert created_events(db) == []


@pytest.mark.parametrize("path", ["relative/backups", "/tmp/../keevah-climbed"])
def test_create_folder_refuses_relative_and_climbing_paths(super_admin_client, db, path, no_fstab):
    resp = create_folder(super_admin_client, path)
    assert resp.status_code in (409, 422), resp.text
    assert not Path("/keevah-climbed").exists() and created_events(db) == []


def test_create_folder_needs_a_folder_location(super_admin_client):
    resp = super_admin_client.post("/api/system/backups/create-folder", headers=H,
                                   json={"location": {"kind": "s3", "bucket": "b", "access_key_id": "k"}})
    assert resp.status_code == 422


@pytest.mark.parametrize("listed", ["the folder", "a folder it's in"])
def test_no_folder_is_created_where_a_nas_should_be_mounted(super_admin_client, db, tmp_path, monkeypatch, listed):
    nas = tmp_path / "nas share"  # with a space, written \040 in fstab
    nas.mkdir()
    folder = nas / "keevah"
    fake_fstab(monkeypatch, tmp_path, [str(folder if listed == "the folder" else nas)], [])
    result = folder_test(super_admin_client, folder)
    assert result["ok"] is False and result["code"] == "nas_not_mounted" and result["can_create"] is False
    assert "This looks like a NAS mount point that isn't mounted. Mount the NAS, then test again." in result["detail"]
    resp = create_folder(super_admin_client, folder)
    assert resp.status_code == 409 and "Mount the NAS" in resp.text
    assert not folder.exists() and created_events(db) == []  # never a local folder where the NAS should be


def test_a_folder_on_a_mounted_nas_can_be_created(super_admin_client, tmp_path, monkeypatch):
    nas = tmp_path / "nas"
    nas.mkdir()
    fake_fstab(monkeypatch, tmp_path, [str(nas)], [str(nas)])
    result = folder_test(super_admin_client, nas / "keevah")
    assert result["code"] == "folder_missing" and result["can_create"] is True
    assert create_folder(super_admin_client, nas / "keevah").json()["created"] is True


def test_a_parent_keevah_cant_write_to_needs_the_folder_made_by_hand(super_admin_client, tmp_path, monkeypatch,
                                                                    no_fstab):
    from backend.services.backup import targets
    folder = tmp_path / "backups"
    real_access = os.access
    monkeypatch.setattr(targets.os, "access",
                        lambda p, mode, **kw: False if Path(p) == tmp_path else real_access(p, mode, **kw))
    monkeypatch.setattr(targets, "_service_user", lambda: "keevah")
    result = folder_test(super_admin_client, folder)
    assert result["code"] == "parent_not_writable" and result["can_create"] is False
    assert f"sudo mkdir {folder} && sudo chown keevah:keevah {folder} && sudo chmod 700 {folder}" in result["detail"]
    assert create_folder(super_admin_client, folder).status_code == 409 and not folder.exists()


def test_a_parent_keevah_isnt_allowed_into_has_its_own_code_and_no_create(super_admin_client, tmp_path,
                                                                          monkeypatch, no_fstab):
    home = tmp_path / "home" / "techadmin"
    home.mkdir(parents=True)
    folder = home / "Backups"
    real_stat = Path.stat

    def closed(self, *a, **kw):
        if self in (home, folder):
            raise PermissionError(13, "Permission denied")
        return real_stat(self, *a, **kw)

    monkeypatch.setattr(Path, "stat", closed)
    result = folder_test(super_admin_client, folder)
    assert result["code"] == "not_allowed" and result["can_create"] is False
    assert "/var/backups/keevah" in result["detail"]
    assert create_folder(super_admin_client, folder).status_code == 409


def test_other_folder_cases_have_their_own_codes(super_admin_client, tmp_path, monkeypatch, no_fstab):
    from backend.services.backup import targets
    file = tmp_path / "a-file"
    file.write_text("x")
    assert folder_test(super_admin_client, file)["code"] == "not_a_folder"
    assert folder_test(super_admin_client, file / "backups")["code"] == "parent_missing"
    folder = tmp_path / "backups"
    folder.mkdir()
    monkeypatch.setattr(targets.os, "access", lambda *a, **kw: False)
    result = folder_test(super_admin_client, folder)
    assert result["code"] == "not_writable" and result["can_create"] is False


def test_a_folder_open_to_other_users_passes_with_a_warning(super_admin_client, tmp_path, no_fstab):
    if os.name == "nt":
        pytest.skip("no mode bits on Windows")
    folder = tmp_path / "backups"
    folder.mkdir()
    folder.chmod(0o755)
    result = folder_test(super_admin_client, folder)
    assert result["ok"] is True and result["code"] is None
    assert result["warning"]["code"] == "open_to_others" and f"chmod 700 {folder}" in result["warning"]["detail"]
    folder.chmod(0o700)
    assert folder_test(super_admin_client, folder)["warning"] is None


def test_without_fstab_no_folder_is_taken_for_a_nas(tmp_path):
    from backend.services.backup.targets import unmounted_mount_point
    none = tmp_path / "none"
    assert unmounted_mount_point(tmp_path / "x", fstab=none, mounts=none) is None
    (tmp_path / "fstab").write_text("# nothing\n\nproc /proc proc defaults 0 0\n/swapfile none swap sw 0 0\n")
    assert unmounted_mount_point(Path("/proc/x"), fstab=tmp_path / "fstab", mounts=none) is None  # /proc is mounted


def test_admins_cannot_create_backup_folders(admin_client, viewer_client, tmp_path):
    for other in (admin_client, viewer_client):
        assert create_folder(other, tmp_path / "backups").status_code == 403
    assert not (tmp_path / "backups").exists()


# ------------------------------------------------------------------ schedules


@pytest.mark.parametrize(("schedule", "after", "expected"), [
    ({"every": "day", "at": "02:30"}, datetime(2026, 11, 9, 1, 0), datetime(2026, 11, 9, 2, 30)),
    ({"every": "day", "at": "02:30"}, datetime(2026, 11, 9, 2, 30), datetime(2026, 11, 10, 2, 30)),
    ({"every": "week", "at": "04:00", "weekday": 6}, datetime(2026, 11, 9, 12, 0), datetime(2026, 11, 15, 4, 0)),
    ({"every": "month", "at": "01:00", "monthday": 1}, datetime(2026, 11, 9), datetime(2026, 12, 1, 1, 0)),
])
def test_next_run_daily_weekly_monthly(schedule, after, expected, monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    assert options.next_run(schedule, after) == expected


def test_next_run_in_a_time_zone(monkeypatch):
    import time as _time

    monkeypatch.setenv("TZ", "UTC")
    _time.tzset()
    # 02:30 in Dubai (UTC+4) is 22:30 UTC the day before; the server here runs on UTC.
    assert options.next_run({"every": "day", "at": "02:30", "time_zone": "Asia/Dubai"},
                            datetime(2026, 11, 9, 12, 0)) == datetime(2026, 11, 9, 22, 30)


async def test_reschedule_moves_the_next_run_without_a_catch_up(engine, tmp_path):
    clock = [datetime(2026, 11, 9, 12, 0)]
    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock", now=lambda: clock[0])
    sched.add(Job("backup_nightly", lambda: None, plan=lambda after: options.next_run({"at": "02:30"}, after)))
    assert await sched.start()
    try:
        [status] = sched.status()
        assert status.next_run_at == datetime(2026, 11, 10, 2, 30)
        assert sched.reschedule("backup_nightly", lambda after: options.next_run(
            {"every": "week", "at": "05:00", "weekday": 2}, after))
        [status] = sched.status()
        assert status.next_run_at == datetime(2026, 11, 11, 5, 0)
        assert not sched.reschedule("nothing", lambda after: after)
    finally:
        await sched.stop()


# ------------------------------------------------------------------ retention, notifications, alerts


def test_retention_by_days_never_removes_the_one_just_written(live, factory, folder, recipient):
    target = FolderTarget(folder)
    for days in (40, 20, 1):
        (folder / archive_name(NOW - timedelta(days=days))).write_bytes(b"old")
    result = runner.run_backup(factory, target, NOW, sources=live, recipient=recipient,
                               keep={"by": "days", "days": 30})
    assert result.ok
    assert target.list() == [archive_name(NOW - timedelta(days=20)), archive_name(NOW - timedelta(days=1)),
                             archive_name(NOW)]
    result = runner.run_backup(factory, target, NOW - timedelta(days=60), sources=live, recipient=recipient,
                               keep={"by": "days", "days": 1})  # the clock went back: still kept
    assert result.ok and archive_name(NOW - timedelta(days=60)) in target.list()


@pytest.fixture
def sent(monkeypatch):
    from backend.services.notifications import email

    out = []
    monkeypatch.setattr(email.EmailChannel, "configured", lambda self, db: True)
    monkeypatch.setattr(email.EmailChannel, "send", lambda self, db, to, notice: out.append((to.email, notice.subject))
                        or (True, "sent"))
    return out


def save_raw(factory, **value):
    with factory() as db:
        db.merge(SystemSetting(key=options.KEY, value=value))
        db.commit()


def test_emails_go_to_the_chosen_addresses_on_failure_only_by_choice(live, factory, folder, recipient, sent,
                                                                    tmp_path):
    base = {"location": {"kind": "folder", "path": str(folder)}, "age_recipient": recipient,
            "keep": {"by": "count", "count": 5}, "schedule": {}}
    save_raw(factory, **base, notify={"to": ["ops@example.com"], "failures_only": True})
    assert runner.run_backup(factory, None, NOW, sources=live).ok
    assert sent == []
    save_raw(factory, **{**base, "location": {"kind": "folder", "path": str(tmp_path / "gone")}},
             notify={"to": ["ops@example.com"], "failures_only": True})
    assert not runner.run_backup(factory, None, NOW + timedelta(hours=1), sources=live).ok
    assert sent == [("ops@example.com", "Keevah backup failed")]
    save_raw(factory, **base, notify={"to": ["ops@example.com", "boss@example.com"], "failures_only": False})
    assert runner.run_backup(factory, None, NOW + timedelta(hours=2), sources=live).ok
    assert sent[1:] == [("ops@example.com", "Keevah backup finished"), ("boss@example.com", "Keevah backup finished")]


def test_unreachable_location_is_its_own_alert(live, factory, db, recipient, tmp_path, alert_engine, outbox):
    save_raw(factory, location={"kind": "folder", "path": str(tmp_path / "unmounted")}, age_recipient=recipient,
             keep={"by": "count", "count": 5}, schedule={}, notify={"to": [], "failures_only": True})
    for hours in (0, 1):
        result = runner.run_backup(factory, None, NOW + timedelta(hours=hours), sources=live)
        assert result.problem == "unreachable"
    [incident] = db.scalars(select(Incident)).all()
    assert incident.title == runner.UNREACHABLE


def test_hourly_check_reports_a_location_gone_between_runs(live, factory, db, folder, recipient, alert_engine):
    save_raw(factory, location={"kind": "folder", "path": str(folder)}, age_recipient=recipient,
             keep={"by": "count", "count": 5}, schedule={}, notify={"to": [], "failures_only": True})
    assert runner.run_backup(factory, None, NOW, sources=live).ok
    folder.rename(folder.with_name("moved"))
    runner.check_health(factory, NOW + timedelta(hours=1))
    runner.check_health(factory, NOW + timedelta(hours=2))
    [incident] = db.scalars(select(Incident)).all()
    assert incident.title == runner.UNREACHABLE


# ------------------------------------------------------------------ the list, and copying to a new location


def test_list_shows_archives_with_size_and_failed_runs(live, factory, folder, recipient, super_admin_client,
                                                       tmp_path, configured):
    assert runner.run_backup(factory, None, NOW, sources=live).ok
    store = FolderTarget(tmp_path / "missing")
    assert not runner.run_backup(factory, store, NOW + timedelta(hours=1), sources=live).ok
    body = super_admin_client.get("/api/system/backups/list").json()
    assert body["location"] == f"the backup folder {configured}" and body["error"] is None
    assert [(r["ok"], r["name"]) for r in body["items"]] == [(False, None), (True, archive_name(NOW))]
    assert body["items"][1]["size_bytes"] > 0 and body["items"][1]["trigger"] == "nightly"


def test_copy_to_the_new_location_never_deletes(factory, tmp_path, recipient, super_admin_client, db):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    names = [archive_name(NOW + timedelta(days=d)) for d in range(3)]
    for name in names:
        (old / name).write_bytes(b"x")
    (new / names[0]).write_bytes(b"already there")
    save_raw(factory, location={"kind": "folder", "path": str(new)}, previous_location={"kind": "folder",
             "path": str(old)}, age_recipient=recipient)
    runner.copy_previous(factory, None)
    assert sorted(p.name for p in new.iterdir()) == names and (new / names[0]).read_bytes() == b"already there"
    assert sorted(p.name for p in old.iterdir()) == names
    db.expire_all()
    assert runner.read_copy(db) | {"at": None} == {"state": "done", "detail": None, "at": None, "copied": 2,
                                                   "total": 2}


# ------------------------------------------------------------------ identity and the licence slot


def test_server_id_is_made_once_and_kept(tmp_path):
    folder = tmp_path / "identity"
    first = identity.ensure_id(folder)
    assert identity.ID_PATTERN.fullmatch(first) and identity.ensure_id(folder) == first
    assert oct(folder.stat().st_mode & 0o777) == "0o700"
    assert licence.SelfHosted(bound_to=first).limits == {} and licence.label("self-hosted") == "Self-hosted"


def test_identity_never_goes_into_a_backup(tmp_path, recipient):
    root = tmp_path / "live"
    root.mkdir()
    sources = make_install(root)
    # A knowledge folder set over the data folder would hold the identity: it's still left out.
    identity.ensure_id(root / "data" / "identity")
    (root / "data" / "identity" / "licence").write_text("a future licence")
    sources = archive.Sources(root=root, database=sources.database, env_file=sources.env_file,
                              knowledge=root / "data", failed_ingest=sources.failed_ingest)
    staging = tmp_path / "staging"
    staging.mkdir()
    plain = archive.build(staging, sources=sources, recipient_text=recipient)
    import tarfile

    with tarfile.open(plain) as tar:
        names = tar.getnames()
    assert not [n for n in names if "identity" in n.split("/")]
    assert archive._allowed("knowledge/identity/server_id") is False


def test_report_downloads_never_go_into_a_backup(tmp_path, recipient):
    root = tmp_path / "live"
    root.mkdir()
    sources = make_install(root)
    held = root / "data" / "report-exports" / "1" / "0a1b.xlsx"
    held.parent.mkdir(parents=True)
    held.write_bytes(b"PK")
    sources = archive.Sources(root=root, database=sources.database, env_file=sources.env_file,
                              knowledge=root / "data", failed_ingest=sources.failed_ingest)
    staging = tmp_path / "staging"
    staging.mkdir()
    plain = archive.build(staging, sources=sources, recipient_text=recipient)
    import tarfile

    with tarfile.open(plain) as tar:
        assert not [n for n in tar.getnames() if "report-exports" in n.split("/")]
    assert archive._allowed("knowledge/report-exports/1/0a1b.xlsx") is False


def test_status_shows_server_id_and_edition(super_admin_client):
    body = super_admin_client.get("/api/system/status").json()
    assert identity.ID_PATTERN.fullmatch(body["server_id"])
    assert body["edition"] == "Self-hosted" and body["reenter"] == []


# ------------------------------------------------------------------ moving to another server


def install_with_secrets(root: Path, key: str) -> archive.Sources:
    """An installation whose database holds data and secrets encrypted with `key`."""
    sources = make_install(root)
    (root / ".env").write_text(f"DB_ENCRYPT_KEY={key}\nGEMINI_API_KEY=fake-gemini-key-for-tests\n"
                               f"PUBLIC_BASE_URL=https://old.example\nBACKEND_URL=http://127.0.0.1:{closed_port()}\n")
    f = Fernet(key.encode())
    con = sqlite3.connect(sources.database)
    con.execute("CREATE TABLE call_logs (id INTEGER PRIMARY KEY, ai_summary TEXT)")
    con.execute("INSERT INTO call_logs (ai_summary) VALUES (?)", (f.encrypt(b"caller wants a quote").decode(),))
    con.execute("CREATE TABLE tenants (id INTEGER PRIMARY KEY, ami_password_enc TEXT, sip_password_enc TEXT, "
                "smtp_password_enc TEXT)")
    con.execute("INSERT INTO tenants (ami_password_enc) VALUES (?)", (f.encrypt(b"pbx-pass").decode(),))
    con.execute("CREATE TABLE system_settings (key TEXT PRIMARY KEY, value JSON)")
    con.execute("INSERT INTO system_settings VALUES ('gemini_api_key', ?)",
                (json.dumps({"key_enc": f.encrypt(b"gemini").decode()}),))
    con.execute("INSERT INTO system_settings VALUES ('ai_notice', ?)",
                (json.dumps({"note": f.encrypt(b"kept data").decode()}),))
    con.commit()
    con.close()
    (sources.knowledge / "1" / "2" / "original.pdf.enc").write_bytes(f.encrypt(b"price list"))
    identity.ensure_id(root / "data" / "identity")
    return sources


def new_server(root: Path, key: str) -> Path:
    (root / "data").mkdir(parents=True)
    (root / ".env").write_text(f"DB_ENCRYPT_KEY={key}\nGEMINI_API_KEY=new-servers-own\n"
                               f"BACKEND_URL=http://127.0.0.1:{closed_port()}\n")
    identity.ensure_id(root / "data" / "identity")
    return root


def test_moving_to_another_server_brings_data_not_secrets(tmp_path, age_identity, recipient, monkeypatch):
    old_key, new_key = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    (tmp_path / "live").mkdir()
    sources = install_with_secrets(tmp_path / "live", old_key)
    monkeypatch.setattr(settings, "db_encrypt_key", old_key)
    staging = tmp_path / "staging"
    staging.mkdir()
    sealed = archive.encrypt(archive.build(staging, sources=sources, recipient_text=recipient), recipient)
    root = new_server(tmp_path / "new", new_key)
    env_before = (root / ".env").read_text()

    code = restore_backup.main([str(sealed), "--apply", "--root", str(root)],
                               stdin=io.StringIO(key_file(age_identity)))

    assert code == 0
    assert (root / ".env").read_text() == env_before  # this server keeps its own settings and keys
    reference = next(root.glob(".env.from-backup-*")).read_text()
    assert "PUBLIC_BASE_URL=https://old.example" in reference and "fake-gemini" not in reference
    new, old = Fernet(new_key.encode()), Fernet(old_key.encode())
    con = sqlite3.connect(root / "keevah.db")
    summary = con.execute("SELECT ai_summary FROM call_logs").fetchone()[0]
    ami = con.execute("SELECT ami_password_enc FROM tenants").fetchone()[0]
    settings_rows = dict(con.execute("SELECT key, value FROM system_settings").fetchall())
    con.close()
    assert new.decrypt(summary.encode()) == b"caller wants a quote"  # data: moved to this server's key
    assert old.decrypt(ami.encode()) == b"pbx-pass"  # secrets: left under the old key, unreadable here
    assert old.decrypt(json.loads(settings_rows["gemini_api_key"])["key_enc"].encode()) == b"gemini"
    assert new.decrypt(json.loads(settings_rows["ai_notice"])["note"].encode()) == b"kept data"
    assert new.decrypt((root / "data" / "knowledge" / "1" / "2" / "original.pdf.enc").read_bytes()) == b"price list"
    assert identity.read_id(root / "data" / "identity") != identity.read_id(tmp_path / "live" / "data" / "identity")


def test_moving_needs_the_key_and_an_installed_server(tmp_path, recipient, monkeypatch, capsys):
    old_key = Fernet.generate_key().decode()
    (tmp_path / "live").mkdir()
    sources = install_with_secrets(tmp_path / "live", old_key)
    monkeypatch.setattr(settings, "db_encrypt_key", old_key)
    staging = tmp_path / "staging"
    staging.mkdir()
    plain = archive.build(staging, sources=sources, recipient_text=recipient)
    root = new_server(tmp_path / "new", Fernet.generate_key().decode())
    assert restore_backup.main([str(plain), "--decrypted", "--root", str(root)], stdin=io.StringIO("")) == 1
    assert "needs the backup's private key" in capsys.readouterr().err
    empty = tmp_path / "empty"
    empty.mkdir()
    assert restore_backup.main([str(plain), "--decrypted", "--root", str(empty)], stdin=io.StringIO("")) == 1
    assert "Install Keevah here" in capsys.readouterr().err


def test_reentry_list_after_a_move(db, monkeypatch):
    from backend.services import crypto

    other = Fernet(Fernet.generate_key())
    db.add(SystemSetting(key="gemini_api_key", value={"key_enc": other.encrypt(b"k").decode()}))
    db.add(SystemSetting(key="email_settings", value={"smtp_password_enc": encrypt_value("readable")}))
    db.commit()
    assert rekey.needs_reentry(db) == [{"label": "Gemini API key", "where": "/settings/ai-models", "count": 1}]
    assert crypto.decrypt_value(db.get(SystemSetting, "email_settings").value["smtp_password_enc"]) == "readable"


# ------------------------------------------------------------------ swapping in, rolling back, the packaged app


def test_moves_are_planned_then_rolled_back_exactly(tmp_path):
    root = tmp_path / "root"
    (root / "data" / "knowledge").mkdir(parents=True)
    (root / "data" / "knowledge" / "old.txt").write_text("old")
    (root / "keevah.db").write_text("old db")
    (root / "keevah.db-wal").write_text("old wal")
    staged = tmp_path / "staged"
    (staged / "knowledge").mkdir(parents=True)
    (staged / "knowledge" / "new.txt").write_text("new")
    (staged / "database.db").write_text("new db")
    parts = [("database", staged / "database.db", root / "keevah.db"),
             ("knowledge", staged / "knowledge", root / "data" / "knowledge")]

    planned = restore_backup.moves(parts, "STAMP")
    assert [(m["kind"], Path(m["to"]).name) for m in planned] == [
        ("aside", "keevah.db.before-restore-STAMP"), ("aside", "keevah.db-wal.before-restore-STAMP"),
        ("aside", "keevah.db-shm.before-restore-STAMP"), ("aside", "keevah.db-journal.before-restore-STAMP"),
        ("in", "keevah.db"), ("aside", "knowledge.before-restore-STAMP"), ("in", "knowledge")]
    assert (root / "keevah.db").read_text() == "old db"  # planning touched nothing

    journal = tmp_path / "journal.json"
    restore_backup.swap(parts, "STAMP", journal)
    assert (root / "keevah.db").read_text() == "new db" and not (root / "keevah.db-wal").exists()
    restore_backup.rollback(journal)
    assert (root / "keevah.db").read_text() == "old db" and (root / "keevah.db-wal").read_text() == "old wal"
    assert [p.name for p in (root / "data" / "knowledge").iterdir()] == ["old.txt"]
    assert not list(root.rglob("*.before-restore-*")) and not journal.exists()


def test_restore_into_the_packaged_apps_data_folder(tmp_path, recipient, age_identity):
    """The packaged app keeps keevah.env in its data folder; paths are recorded from there."""
    data = tmp_path / "live"
    data.mkdir()
    sources = make_install(data)
    (data / ".env").rename(data / "keevah.env")
    sources = archive.Sources(root=data, database=sources.database, env_file=data / "keevah.env",
                              knowledge=sources.knowledge, failed_ingest=sources.failed_ingest)
    staging = tmp_path / "staging"
    staging.mkdir()
    sealed = archive.encrypt(archive.build(staging, sources=sources, recipient_text=recipient), recipient)
    target = tmp_path / "target"
    target.mkdir()
    (target / "keevah.env").write_text(f"BACKEND_URL=http://127.0.0.1:{closed_port()}\n")
    import shutil

    shutil.copytree(data / "identity", target / "identity")  # the same machine (packaged: identity/ by keevah.env)

    code = restore_backup.main([str(sealed), "--apply", "--root", str(target)],
                               stdin=io.StringIO(key_file(age_identity)))

    assert code == 0
    assert "DB_ENCRYPT_KEY" in (target / "keevah.env").read_text()
    assert not (target / ".env").exists()
    assert rows_in(target / "keevah.db") == 200


# ------------------------------------------------------------------ restore from the dashboard


@pytest.fixture
def dashboard(tmp_path, monkeypatch, live, recipient):
    """A backup of `live` and a dashboard whose 'Keevah folder' is that same installation (the same server)."""
    staging = tmp_path / "build"
    staging.mkdir()
    sealed = archive.encrypt(archive.build(staging, sources=live, recipient_text=recipient), recipient)
    monkeypatch.setattr(restore, "root", lambda: live.root)
    monkeypatch.setenv(restore.LAUNCHER_ENV, "1")
    return sealed


def upload(client, path: Path, chunk: int = 1000) -> str:
    data = path.read_bytes()
    upload_id = client.post("/api/system/backups/restore/uploads", headers=H, json={"size": len(data)}).json()["id"]
    for offset in range(0, len(data), chunk):
        resp = client.put(f"/api/system/backups/restore/uploads/{upload_id}", params={"offset": offset},
                          headers={**H, "Content-Type": "application/octet-stream"},
                          content=data[offset:offset + chunk])
        assert resp.status_code == 200, resp.text
    return upload_id


def test_dashboard_restore_upload_check_and_request(dashboard, super_admin_client, super_admin, age_identity, db):
    upload_id = upload(super_admin_client, dashboard)
    wrong = super_admin_client.post("/api/system/backups/restore/check", headers=H,
                                    json={"upload_id": upload_id, "key": str(x25519.Identity.generate())})
    assert wrong.status_code == 400 and "doesn't open this backup" in wrong.text

    upload_id = upload(super_admin_client, dashboard)
    checked = super_admin_client.post("/api/system/backups/restore/check", headers=H,
                                      json={"upload_id": upload_id, "key": str(age_identity)})
    assert checked.status_code == 200, checked.text
    assert checked.json()["same_server"] is True and checked.json()["edition"] == "Self-hosted"
    staged = restore.staged()
    assert (staged / "database.db").is_file() and not (staged / "keys.age").exists()
    assert not any(str(age_identity).encode() in p.read_bytes() for p in restore.home().rglob("*") if p.is_file())

    refused = super_admin_client.post("/api/system/backups/restore", headers=H, json={"current_password": "wrong"})
    assert refused.status_code == 400
    resp = super_admin_client.post("/api/system/backups/restore", headers=H,
                                   json={"current_password": DEFAULT_PASSWORD})
    assert resp.status_code == 202, resp.text
    request = json.loads((restore.home() / "request.json").read_text())
    assert request["staged"] == str(staged) and request["requested_by"] == super_admin.id
    state = super_admin_client.get("/api/system/backups/restore").json()
    assert state["pending"] is True and state["helper"] == "launcher"
    actions = [e.action for e in db.scalars(select(AuditEvent).where(AuditEvent.action.like("backup.restore%")))]
    assert actions == ["backup.restore_checked", "backup.restore_checked", "backup.restore_refused",
                       "backup.restore_requested"]


def test_uploads_stay_in_their_folder_and_their_size(dashboard, super_admin_client):
    start = super_admin_client.post("/api/system/backups/restore/uploads", headers=H, json={"size": 10})
    upload_id = start.json()["id"]
    url = f"/api/system/backups/restore/uploads/{upload_id}"
    bad_offset = super_admin_client.put(url, params={"offset": 5}, headers=H, content=b"12345")
    assert bad_offset.status_code == 409
    too_much = super_admin_client.put(url, params={"offset": 0}, headers=H, content=b"x" * 11)
    assert too_much.status_code == 409
    for bad in ("../../etc", "a" * 32 + "/..", "not-hex"):
        assert super_admin_client.put(f"/api/system/backups/restore/uploads/{bad}", params={"offset": 0},
                                      headers=H, content=b"x").status_code in (404, 405, 409)
    too_big = super_admin_client.post("/api/system/backups/restore/uploads", headers=H,
                                      json={"size": restore.MAX_UPLOAD_BYTES + 1})
    assert too_big.status_code == 422
    assert sorted(p.name for p in (restore.home() / "uploads").iterdir()) == [f"{upload_id}.json",
                                                                              f"{upload_id}.part"]


def test_a_listed_backup_can_be_checked(dashboard, super_admin_client, age_identity, factory, configured):
    name = archive_name(NOW)
    (configured / name).write_bytes(dashboard.read_bytes())
    resp = super_admin_client.post("/api/system/backups/restore/check", headers=H,
                                   json={"backup": name, "key": str(age_identity)})
    assert resp.status_code == 200, resp.text
    bad = super_admin_client.post("/api/system/backups/restore/check", headers=H,
                                  json={"backup": "../../etc/passwd", "key": str(age_identity)})
    assert bad.status_code == 400


def test_no_helper_no_restore(dashboard, super_admin_client, age_identity, monkeypatch):
    monkeypatch.delenv(restore.LAUNCHER_ENV)
    upload_id = upload(super_admin_client, dashboard)
    assert super_admin_client.post("/api/system/backups/restore/check", headers=H,
                                   json={"upload_id": upload_id, "key": str(age_identity)}).status_code == 200
    resp = super_admin_client.post("/api/system/backups/restore", headers=H,
                                   json={"current_password": DEFAULT_PASSWORD})
    assert resp.status_code == 409 and "no restore helper" in resp.text


def test_the_helper_step_applies_the_staged_backup_and_reports(dashboard, super_admin_client, age_identity, live,
                                                               db, super_admin):
    upload_id = upload(super_admin_client, dashboard)
    super_admin_client.post("/api/system/backups/restore/check", headers=H,
                            json={"upload_id": upload_id, "key": str(age_identity)})
    (live.root / "keevah.db").unlink()
    status = restore.home() / "status.json"
    code = restore_backup.main(["--staged", str(restore.staged()), "--apply", "--root", str(live.root),
                                "--status", str(status), "--id", "run1", "--by", str(super_admin.id)])
    assert code == 0
    assert rows_in(live.root / "keevah.db") == 200
    assert json.loads(status.read_text())["step"] == "restored"
    # The launcher (or the root helper) marks it succeeded once Keevah answers; the backend audits it once.
    value = json.loads(status.read_text())
    status.write_text(json.dumps({**value, "outcome": "succeeded"}))
    restore.report_outcome(db)
    restore.report_outcome(db)
    events = db.scalars(select(AuditEvent).where(AuditEvent.action == "backup.restore_completed")).all()
    assert len(events) == 1 and events[0].actor_id == super_admin.id


def test_an_existing_folder_where_a_nas_should_be_mounted_is_refused(super_admin_client, tmp_path, monkeypatch):
    """An empty mount point exists even when the NAS isn't mounted: backups there would fill the local disk."""
    folder = tmp_path / "nas"
    folder.mkdir()
    fake_fstab(monkeypatch, tmp_path, [str(folder)], [])
    result = folder_test(super_admin_client, folder)
    assert result["ok"] is False and result["code"] == "nas_not_mounted"
    fake_fstab(monkeypatch, tmp_path, [str(folder)], [str(folder)])  # mounted: fine
    assert folder_test(super_admin_client, folder)["ok"] is True
