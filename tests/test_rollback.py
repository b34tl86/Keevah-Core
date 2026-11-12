"""Rolling back to an earlier version (#19): the versions on offer, whether they run on today's data, the request
to the updater, and how a finished rollback is recorded and told."""
import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from backend.database import utcnow
from backend.models import AuditEvent
from backend.services import rollback, updates
from tests.conftest import DEFAULT_PASSWORD

H = {"X-CSRF-Token": "test-csrf-token"}
URL = "/api/system/updates"
BACKUP = "keevah-backup-20261105T120000Z.tar.gz.age"
NOW = datetime(2026, 11, 5, 12, 0)


@pytest.fixture
def update_dir(tmp_path, monkeypatch):
    (tmp_path / "request").mkdir()
    monkeypatch.setattr(updates.settings, "update_dir", str(tmp_path))
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: False)
    monkeypatch.setattr(updates, "installed_version", lambda: "1.6.0")
    return tmp_path


def _history(folder, *installs):
    (folder / "history.json").write_text(json.dumps({"installs": list(installs)}))


@pytest.fixture
def three_versions(update_dir):
    _history(update_dir,
             {"version": "1.4.0", "at": None, "how": "before"},
             {"version": "1.5.0", "at": "2026-11-01T10:00:00", "by": 1, "how": "update", "backup": BACKUP},
             {"version": "1.6.0", "at": "2026-11-04T10:00:00", "by": 1, "how": "update",
              "backup": "keevah-backup-20261104T095900Z.tar.gz.age"})
    return update_dir


# ------------------------------------------------------------------ the versions on offer


def test_the_last_two_earlier_versions_are_offered_newest_first(three_versions):
    found = rollback.targets(rollback.history(), "1.6.0")
    assert [t["version"] for t in found] == ["1.5.0", "1.4.0"]
    # The backup taken when each was updated away from.
    assert found[0]["backup"] == "keevah-backup-20261104T095900Z.tar.gz.age" and found[1]["backup"] == BACKUP


def test_only_two_and_only_older_ones(update_dir):
    _history(update_dir, *[{"version": v, "how": "update"} for v in ("1.2.0", "1.3.0", "1.4.0", "1.5.0", "1.6.0",
                                                                      "1.7.0")])
    assert [t["version"] for t in rollback.targets(rollback.history(), "1.6.0")] == ["1.5.0", "1.4.0"]


def test_a_version_rolled_back_from_is_listed_once(update_dir):
    _history(update_dir, *[{"version": v, "how": "update"} for v in ("1.4.0", "1.5.0", "1.6.0", "1.5.0", "1.6.0")])
    assert [t["version"] for t in rollback.targets(rollback.history(), "1.6.0")] == ["1.5.0", "1.4.0"]


def test_history_that_isnt_right_is_ignored(update_dir):
    (update_dir / "history.json").write_text("{not json")
    assert rollback.history() == []
    _history(update_dir, {"version": "latest"}, "x", {"version": "1.5.0", "backup": "../etc/passwd"},
             {"version": "1.5.1", "backup": "keevah-org-acme-20261105T120000Z.tar.gz.age"})
    assert [(i["version"], i["backup"]) for i in rollback.history()] == [("1.5.0", None), ("1.5.1", None)]


def test_a_release_older_code_cant_run_on_needs_the_backup(monkeypatch):
    monkeypatch.setattr(rollback, "NO_ROLLBACK_PAST", {"1.6.0": "The calls table changed."})
    assert rollback.compatibility("1.6.0", "1.5.0") == "The calls table changed."
    assert rollback.compatibility("1.7.0", "1.6.0") is None
    assert rollback.compatibility("1.5.1", "1.5.0") is None
    assert rollback.compatibility("1.6.0", "1.0.0") == "The calls table changed."


def test_the_memberships_release_is_a_barrier():
    assert rollback.compatibility("1.14.2", "1.1.0")
    assert rollback.compatibility("1.14.2", "1.2.0") is None


# ------------------------------------------------------------------ the API


def test_the_versions_page(db, super_admin_client, three_versions):
    body = super_admin_client.get(f"{URL}/versions").json()
    assert body["available"] and body["installed"] == "1.6.0" and body["installed_at"] == "2026-11-04T10:00:00"
    assert [t["version"] for t in body["targets"]] == ["1.5.0", "1.4.0"]
    first = body["targets"][0]
    assert first["compatible"] and first["backup"]["name"] == "keevah-backup-20261104T095900Z.tar.gz.age"
    assert first["backup"]["at"] == "2026-11-04T09:59:00" and first["calls_since"] == 0
    assert body["auto_rollback"] is False and body["restore_helper"] is False


def test_without_the_updater_it_says_to_install_the_previous_package(super_admin_client, monkeypatch):
    monkeypatch.setattr(updates.settings, "update_dir", "")
    body = super_admin_client.get(f"{URL}/versions").json()
    assert body["available"] is False and body["targets"] == [] and "releases" in body["releases_url"]
    response = super_admin_client.post(f"{URL}/rollback", json={"version": "1.5.0", "data": "keep",
                                                                 "current_password": DEFAULT_PASSWORD}, headers=H)
    assert response.status_code == 409 and "previous release's package" in response.json()["detail"]


def test_rolling_back_keeps_todays_data_and_asks_the_updater(db, super_admin_client, three_versions, monkeypatch):
    sent = []
    monkeypatch.setattr(updates, "_tell", lambda _db, subject, lines, severity="info": sent.append(subject))
    wrong = super_admin_client.post(f"{URL}/rollback", json={"version": "1.5.0", "data": "keep",
                                                              "current_password": "nope"}, headers=H)
    assert wrong.status_code == 400
    response = super_admin_client.post(f"{URL}/rollback", json={"version": "1.5.0", "data": "keep",
                                                                 "current_password": DEFAULT_PASSWORD}, headers=H)
    assert response.status_code == 202
    asked = json.loads((three_versions / "request" / "update.json").read_text())
    assert (asked["action"], asked["tag"], asked["restore"]) == ("rollback", "v1.5.0", None)
    assert response.json()["preparing"]["action"] == "rollback"
    db.expire_all()
    event = db.query(AuditEvent).filter_by(action="system.rollback_requested").one()
    assert event.details == {"from": "1.6.0", "to": "1.5.0", "data": "keep", "backup": None}
    assert sent == ["Keevah is rolling back to 1.5.0"]

    again = super_admin_client.post(f"{URL}/rollback", json={"version": "1.5.0", "data": "keep",
                                                              "current_password": DEFAULT_PASSWORD}, headers=H)
    assert again.status_code == 409


def test_only_a_version_on_offer(super_admin_client, three_versions):
    for version in ("1.3.0", "1.6.0", "1.7.0"):
        response = super_admin_client.post(f"{URL}/rollback", json={"version": version, "data": "keep",
                                                                     "current_password": DEFAULT_PASSWORD}, headers=H)
        assert response.status_code == 422 and response.json()["detail"][0]["loc"][-1] == "version"


def test_past_a_barrier_only_the_backup_will_do(super_admin_client, three_versions, monkeypatch):
    monkeypatch.setattr(rollback, "NO_ROLLBACK_PAST", {"1.6.0": "The calls table changed."})
    response = super_admin_client.post(f"{URL}/rollback", json={"version": "1.5.0", "data": "keep",
                                                                 "current_password": DEFAULT_PASSWORD}, headers=H)
    assert response.status_code == 422 and response.json()["detail"][0]["loc"][-1] == "data"
    assert super_admin_client.get(f"{URL}/versions").json()["targets"][0]["compatible"] is False


def test_restoring_the_backup_checks_it_with_the_key_first(db, super_admin_client, three_versions, monkeypatch):
    from backend.services.backup import restore

    monkeypatch.setattr(updates, "_tell", lambda *a, **kw: None)
    body = {"version": "1.5.0", "data": "restore", "current_password": DEFAULT_PASSWORD}
    response = super_admin_client.post(f"{URL}/rollback", json=body, headers=H)
    assert response.status_code == 409 and "restore helper" in response.json()["detail"]

    monkeypatch.setattr(restore, "helper", lambda: "linux")
    response = super_admin_client.post(f"{URL}/rollback", json=body, headers=H)
    assert response.status_code == 422 and response.json()["detail"][0]["loc"][-1] == "key"

    checked = []

    def verify(_db, *, upload_id, backup_name, key_text):
        checked.append(backup_name)
        if key_text != "AGE-SECRET-KEY-1RIGHT":
            raise restore.RestoreRefused("That key doesn't open this backup.")
        return {"created_at": "2026-11-04T09:59:00"}

    monkeypatch.setattr(restore, "verify", verify)
    response = super_admin_client.post(f"{URL}/rollback", json={**body, "key": "AGE-SECRET-KEY-1WRONG"}, headers=H)
    assert response.status_code == 422 and "doesn't open" in response.json()["detail"][0]["msg"]
    assert not (three_versions / "request" / "update.json").exists()

    response = super_admin_client.post(f"{URL}/rollback", json={**body, "key": "AGE-SECRET-KEY-1RIGHT"}, headers=H)
    assert response.status_code == 202
    assert checked[-1] == "keevah-backup-20261104T095900Z.tar.gz.age"
    asked = json.loads((three_versions / "request" / "update.json").read_text())
    assert len(asked["restore"]) == 16
    assert "RIGHT" not in json.dumps(asked) and "RIGHT" not in response.text


def test_automatic_rollback_is_off_until_turned_on_and_audited(db, super_admin_client, update_dir):
    assert super_admin_client.get(f"{URL}/versions").json()["auto_rollback"] is False
    response = super_admin_client.put(f"{URL}/auto-rollback", json={"enabled": True}, headers=H)
    assert response.status_code == 200 and response.json()["auto_rollback"] is True
    assert db.query(AuditEvent).filter_by(action="system.auto_rollback_changed").one().details == {"enabled": True}


def test_admins_cant_roll_back(admin_client, three_versions):
    assert admin_client.get(f"{URL}/versions").status_code == 403
    body = {"version": "1.5.0", "data": "keep", "current_password": DEFAULT_PASSWORD}
    assert admin_client.post(f"{URL}/rollback", json=body, headers=H).status_code == 403


# ------------------------------------------------------------------ recording and telling


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def test_the_update_request_carries_the_backup_and_automatic_rollback(db, factory, super_admin, update_dir,
                                                                        monkeypatch):
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: True)
    monkeypatch.setattr(updates.backups, "run_backup", lambda *a, **kw: updates.backups.BackupResult(
        ok=True, at=NOW, size_bytes=1, name=BACKUP, detail="ok", where="the backup folder /b"))
    state = updates.read_state(db)
    state[rollback.AUTO_KEY] = True
    updates._save_state(db, state)
    db.commit()
    updates.start(db, super_admin, "v1.7.0", now=NOW, backup={"mode": "location"})
    updates.prepare(factory, "v1.7.0", super_admin.id, NOW)
    asked = updates.pending_request()
    assert (asked["action"], asked["backup"], asked["auto_rollback"]) == ("update", BACKUP, True)


@pytest.mark.parametrize(("outcome", "action", "subject"), [
    ("succeeded", "system.rollback_succeeded", "Keevah is back on 1.5.0"),
    ("failed", "system.rollback_failed", "Keevah couldn't roll back to 1.5.0"),
    ("rolled_back", "system.rollback_failed", "Keevah couldn't roll back to 1.5.0"),
])
def test_a_finished_rollback_is_audited_and_told_once(db, factory, super_admin, update_dir, monkeypatch, outcome,
                                                      action, subject):
    sent = []
    monkeypatch.setattr(updates, "_tell", lambda _db, subj, lines, severity="info": sent.append(subj))
    run = {"id": "r9", "action": "rollback", "from": "1.6.0", "to": "1.5.0", "requested_by": super_admin.id,
           "step": "done", "outcome": outcome, "detail": "x"}
    (update_dir / "status.json").write_text(json.dumps(run))
    updates.tick(factory, NOW)
    updates.tick(factory, NOW + timedelta(seconds=30))
    db.expire_all()
    assert [e.action for e in db.query(AuditEvent).filter(AuditEvent.action.like("system.%"))] == [action]
    assert sent == [subject]


def test_an_automatic_rollback_after_an_update_is_told(db, factory, super_admin, update_dir, monkeypatch):
    sent = []
    monkeypatch.setattr(updates, "_tell", lambda _db, subj, lines, severity="info": sent.append(subj))
    run = {"id": "r10", "action": "update", "from": "1.6.0", "to": "1.7.0", "requested_by": super_admin.id,
           "step": "done", "outcome": "rolled_back", "detail": "put back automatically"}
    (update_dir / "status.json").write_text(json.dumps(run))
    updates.tick(factory, utcnow())
    assert sent == ["The update to Keevah 1.7.0 failed, so 1.6.0 was put back"]
