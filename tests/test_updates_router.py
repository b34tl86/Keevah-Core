"""System health → Updates: the API."""
import json
from datetime import datetime, timedelta

import pytest

from backend.database import utcnow
from backend.models import AuditEvent
from backend.services import updates
from tests.conftest import DEFAULT_PASSWORD

H = {"X-CSRF-Token": "test-csrf-token"}
URL = "/api/system/updates"
NO_BACKUP = {"backup": "none", "confirm_no_backup": True}


@pytest.fixture
def update_dir(tmp_path, monkeypatch):
    (tmp_path / "request").mkdir()
    monkeypatch.setattr(updates.settings, "update_dir", str(tmp_path))
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: False)
    return tmp_path


@pytest.fixture
def release_out(db, update_dir, monkeypatch):
    """GitHub has 1.5.0 and this server runs 1.4.0."""
    monkeypatch.setattr(updates, "installed_version", lambda: "1.4.0")
    monkeypatch.setattr(updates, "list_tags", lambda token="": ["v1.4.0", "v1.5.0", "v1.6.0-rc.1"])
    monkeypatch.setattr(updates, "changelog_at", lambda tag, token="": "## [1.5.0] - 2026-11-20\n\n- **Updates.**\n")
    updates.check(db)
    return update_dir


def _actions(db):
    db.expire_all()
    return [e.action for e in db.query(AuditEvent).order_by(AuditEvent.id) if e.action.startswith("system.update")]


def test_not_available_without_the_installers_updater(super_admin_client, monkeypatch):
    monkeypatch.setattr(updates.settings, "update_dir", "")
    body = super_admin_client.get(URL).json()
    assert body["available"] is False and body["latest"] is None
    assert super_admin_client.post(f"{URL}/check", headers=H).status_code == 409
    response = super_admin_client.post(URL, json={"current_password": DEFAULT_PASSWORD}, headers=H)
    assert response.status_code == 409 and "by hand" in response.json()["detail"]


def test_the_page_shows_the_newer_release_and_whats_in_it(super_admin_client, release_out):
    body = super_admin_client.get(URL).json()
    assert body["available"] and body["installed"] == "1.4.0" and body["latest"] == "1.5.0"
    assert body["notes"] == [{"version": "1.5.0", "date": "2026-11-20", "body": "- **Updates.**"}]
    assert body["check"]["ok"] is True and body["run"] is None and body["live_calls"] == 0
    assert body["backups"] is False


def test_update_now_needs_the_password_and_writes_the_request(db, super_admin_client, release_out):
    wrong = super_admin_client.post(URL, json={"current_password": "not it", **NO_BACKUP}, headers=H)
    assert wrong.status_code == 400 and wrong.json()["detail"][0]["loc"] == ["body", "current_password"]
    assert _actions(db) == ["system.update_refused"]

    response = super_admin_client.post(URL, json={"current_password": DEFAULT_PASSWORD, **NO_BACKUP}, headers=H)
    assert response.status_code == 202
    assert json.loads((release_out / "request" / "update.json").read_text())["tag"] == "v1.5.0"
    assert _actions(db) == ["system.update_refused", "system.update_backup_skipped", "system.update_started"]

    again = super_admin_client.post(URL, json={"current_password": DEFAULT_PASSWORD, **NO_BACKUP}, headers=H)
    assert again.status_code == 409 and again.json()["detail"] == "An update is already under way."


def test_up_to_date_is_refused(super_admin_client, release_out, monkeypatch):
    monkeypatch.setattr(updates, "installed_version", lambda: "1.5.0")
    assert super_admin_client.get(URL).json()["latest"] is None
    response = super_admin_client.post(URL, json={"current_password": DEFAULT_PASSWORD}, headers=H)
    assert response.status_code == 409 and response.json()["detail"] == "Keevah is up to date."


def test_scheduling_cancelling_and_its_limits(db, super_admin_client, release_out):
    def at(delta):
        return {"current_password": DEFAULT_PASSWORD, "at": (utcnow() + delta).isoformat() + "Z", **NO_BACKUP}

    past = super_admin_client.post(URL, json=at(timedelta(seconds=-5)), headers=H)
    assert past.status_code == 422 and past.json()["detail"][0]["msg"] == "Choose a time at least a minute from now."
    far = super_admin_client.post(URL, json=at(timedelta(days=31)), headers=H)
    assert far.status_code == 422 and far.json()["detail"][0]["msg"] == "Choose a time within the next 30 days."

    response = super_admin_client.post(URL, json=at(timedelta(hours=3)), headers=H)
    assert response.status_code == 202
    scheduled = response.json()["scheduled"]
    assert scheduled["version"] == "1.5.0" and scheduled["by"]
    assert datetime.fromisoformat(scheduled["at"]) > utcnow() + timedelta(hours=2)
    assert not (release_out / "request" / "update.json").exists()

    # A new time replaces it.
    assert super_admin_client.post(URL, json=at(timedelta(hours=5)), headers=H).status_code == 202

    assert super_admin_client.delete(f"{URL}/scheduled", headers=H).status_code == 204
    assert super_admin_client.get(URL).json()["scheduled"] is None
    assert super_admin_client.delete(f"{URL}/scheduled", headers=H).status_code == 204  # nothing left: same outcome
    assert _actions(db) == ["system.update_backup_skipped", "system.update_scheduled", "system.update_backup_skipped",
                            "system.update_scheduled", "system.update_cancelled"]


def test_a_running_update_shows_its_step_and_log(super_admin_client, release_out):
    (release_out / "status.json").write_text(json.dumps(
        {"id": "r1", "from": "1.4.0", "to": "1.5.0", "step": "installing", "outcome": None,
         "started_at": "2026-11-05T12:00:00", "secret": "never shown"}))
    (release_out / "update.log").write_text("==> Installing\n  ✓ done\n")
    body = super_admin_client.get(URL).json()
    assert body["run"]["step"] == "installing" and "secret" not in body["run"]
    assert body["log"] == ["==> Installing", "  ✓ done"]
    response = super_admin_client.post(URL, json={"current_password": DEFAULT_PASSWORD}, headers=H)
    assert response.status_code == 409


def test_only_super_admins(admin_client, release_out):
    assert admin_client.get(URL).status_code == 403
    assert admin_client.post(URL, json={"current_password": DEFAULT_PASSWORD}, headers=H).status_code == 403


TOKEN = "github_pat_" + "Ab3" * 20 + "WXYZ"


def test_a_github_token_is_tried_saved_and_used_for_the_check(db, super_admin_client, release_out, monkeypatch):
    seen = []
    monkeypatch.setattr(updates, "list_tags", lambda token="": seen.append(token) or ["v1.4.0", "v1.5.0"])
    response = super_admin_client.put(f"{URL}/github-token", json={"token": f"  {TOKEN}  "}, headers=H)
    assert response.status_code == 200
    body = response.json()
    assert body["github_token"] == {"configured": True, "last4": "WXYZ"} and TOKEN not in response.text
    assert seen == [TOKEN, TOKEN]  # tried first, then the check with it
    assert body["latest"] == "1.5.0" and body["check"]["ok"]
    assert super_admin_client.get(URL).json()["github_token"]["last4"] == "WXYZ"
    event = db.query(AuditEvent).filter_by(action="system.github_token_updated").one()
    assert event.details == {"last4": "WXYZ", "checked_with_github": True}

    response = super_admin_client.delete(f"{URL}/github-token", headers=H)
    assert response.status_code == 200 and response.json()["github_token"] == {"configured": False, "last4": None}
    assert db.query(AuditEvent).filter_by(action="system.github_token_removed").count() == 1
    assert super_admin_client.delete(f"{URL}/github-token", headers=H).status_code == 200  # nothing to remove: fine
    assert db.query(AuditEvent).filter_by(action="system.github_token_removed").count() == 1


def test_a_token_github_refuses_is_not_saved(db, super_admin_client, release_out, monkeypatch):
    def refused(token=""):
        raise updates.UpdateError(updates.TOKEN_REFUSED)

    monkeypatch.setattr(updates, "list_tags", refused)
    response = super_admin_client.put(f"{URL}/github-token", json={"token": TOKEN}, headers=H)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "token"]
    assert updates.stored_token(db) == ""


def test_a_token_is_saved_when_github_cant_be_reached(db, super_admin_client, release_out, monkeypatch):
    def unreachable(token=""):
        raise updates.UpdateError(updates.UNREACHABLE)

    monkeypatch.setattr(updates, "list_tags", unreachable)
    response = super_admin_client.put(f"{URL}/github-token", json={"token": TOKEN}, headers=H)
    assert response.status_code == 200 and response.json()["github_token"]["configured"]
    assert db.query(AuditEvent).filter_by(action="system.github_token_updated").one().details["checked_with_github"] is False


@pytest.mark.parametrize("token", ["short", "ghp_" + "a" * 30 + "\nX", "ghp_" + "a" * 30 + " b", "ghp_" + "a" * 30 + '"'])
def test_only_something_shaped_like_a_token_is_accepted(super_admin_client, release_out, token):
    assert super_admin_client.put(f"{URL}/github-token", json={"token": token}, headers=H).status_code == 422


def _field(response):
    return response.json()["detail"][0]["loc"][-1]


def test_without_backups_a_choice_is_needed_and_skipping_is_confirmed_and_audited(db, super_admin_client,
                                                                                   release_out):
    body = {"current_password": DEFAULT_PASSWORD}
    response = super_admin_client.post(URL, json=body, headers=H)
    assert response.status_code == 422 and _field(response) == "backup"
    response = super_admin_client.post(URL, json={**body, "backup": "location"}, headers=H)
    assert response.status_code == 422 and _field(response) == "backup"
    response = super_admin_client.post(URL, json={**body, "backup": "none"}, headers=H)
    assert response.status_code == 422 and _field(response) == "confirm_no_backup"
    assert _actions(db) == []

    response = super_admin_client.post(URL, json={**body, **NO_BACKUP}, headers=H)
    assert response.status_code == 202
    db.expire_all()
    skipped = db.query(AuditEvent).filter_by(action="system.update_backup_skipped").one()
    assert skipped.details == {"from": "1.4.0", "to": "1.5.0", "backups_set_up": False, "scheduled": False}


def test_a_one_off_backup_to_download_needs_a_public_key(super_admin_client, release_out, monkeypatch):
    from pyrage import x25519

    monkeypatch.setattr(updates.backups, "run_backup", lambda *a, **kw: None)  # the background task: not run here
    body = {"current_password": DEFAULT_PASSWORD, "backup": "download"}
    response = super_admin_client.post(URL, json=body, headers=H)
    assert response.status_code == 422 and _field(response) == "age_recipient"
    response = super_admin_client.post(URL, json={**body, "age_recipient": "age1nope"}, headers=H)
    assert response.status_code == 422 and _field(response) == "age_recipient"
    at = (utcnow() + timedelta(hours=3)).isoformat() + "Z"
    key = str(x25519.Identity.generate().to_public())
    response = super_admin_client.post(URL, json={**body, "age_recipient": key, "at": at}, headers=H)
    assert response.status_code == 422 and _field(response) == "backup"  # can't be scheduled

    response = super_admin_client.post(URL, json={**body, "age_recipient": key}, headers=H)
    assert response.status_code == 202
    preparing = response.json()["preparing"]
    assert preparing["backup"] == {"mode": "download", "also_download": False, "if_set_up": False}
    assert key not in response.text  # the choice is shown without its key


def test_with_backups_set_up_the_backup_goes_to_the_location(db, super_admin_client, release_out, monkeypatch):
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: True)
    monkeypatch.setattr(updates.backups, "run_backup", lambda *a, **kw: None)
    at = (utcnow() + timedelta(hours=3)).isoformat() + "Z"
    body = {"current_password": DEFAULT_PASSWORD}
    response = super_admin_client.post(URL, json={**body, "at": at, "also_download": True}, headers=H)
    assert response.status_code == 422 and _field(response) == "also_download"
    response = super_admin_client.post(URL, json={**body, "at": at}, headers=H)
    assert response.status_code == 202 and response.json()["scheduled"]["backup"]["mode"] == "location"

    response = super_admin_client.post(URL, json={**body, "also_download": True}, headers=H)
    assert response.status_code == 202
    assert response.json()["preparing"]["backup"] == {"mode": "location", "also_download": True, "if_set_up": False}
    assert response.json()["preparing"]["step"] == "backing_up"


def test_unticking_the_backup_is_audited_when_backups_are_set_up(db, super_admin_client, release_out, monkeypatch):
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: True)
    response = super_admin_client.post(URL, json={"current_password": DEFAULT_PASSWORD, **NO_BACKUP}, headers=H)
    assert response.status_code == 202
    db.expire_all()
    skipped = db.query(AuditEvent).filter_by(action="system.update_backup_skipped").one()
    assert skipped.details["backups_set_up"] is True


def test_continue_and_cancel_after_the_download(db, super_admin, super_admin_client, release_out, monkeypatch):
    assert super_admin_client.post(f"{URL}/continue", headers=H).status_code == 409
    state = updates.read_state(db)
    state["preparing"] = {"tag": "v1.5.0", "at": utcnow().isoformat(), "by": super_admin.id, "step": "download",
                          "error": None, "backed_up_at": utcnow().isoformat(), "backup": {"mode": "download"}}
    state["backup_for"] = {"version": "1.5.0", "name": "keevah-20261105T120000Z.tar.gz.age", "label": "x",
                           "download": {"name": "keevah-20261105T120000Z.tar.gz.age"}}
    updates._save_state(db, state)
    db.commit()
    monkeypatch.setattr(updates.backups, "waiting_download", lambda name: release_out)
    response = super_admin_client.post(f"{URL}/continue", headers=H)
    assert response.status_code == 409 and "Download the backup first" in response.json()["detail"]

    monkeypatch.setattr(updates.backups, "waiting_download", lambda name: None)
    response = super_admin_client.post(f"{URL}/continue", headers=H)
    assert response.status_code == 200 and response.json()["preparing"]["step"] == "waiting"
    assert json.loads((release_out / "request" / "update.json").read_text())["tag"] == "v1.5.0"


def test_cancel_an_update_waiting_for_its_download(db, super_admin, super_admin_client, release_out):
    state = updates.read_state(db)
    state["preparing"] = {"tag": "v1.5.0", "at": utcnow().isoformat(), "by": super_admin.id, "step": "download",
                          "error": None, "backed_up_at": utcnow().isoformat()}
    updates._save_state(db, state)
    db.commit()
    response = super_admin_client.delete(f"{URL}/preparing", headers=H)
    assert response.status_code == 200 and response.json()["preparing"] is None
    assert _actions(db) == ["system.update_cancelled"]


def test_the_backup_plan_without_backups(super_admin_client, release_out):
    plan = super_admin_client.get(f"{URL}/backup-plan").json()
    assert plan["configured"] is False and plan["has_key"] is False and plan["location"] is None
    assert plan["last_backup_at"] is None and plan["enough"] is True


def test_the_backup_plan_names_the_location_and_its_free_space(super_admin_client, release_out, monkeypatch, tmp_path):
    from backend.services.backup.targets import FolderTarget

    folder = tmp_path / "backups"
    folder.mkdir()
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: True)
    monkeypatch.setattr(updates.backups, "current_target", lambda _db=None: FolderTarget(folder))
    plan = super_admin_client.get(f"{URL}/backup-plan").json()
    assert plan["configured"] is True and plan["location"] == f"the backup folder {folder}"
    assert "password" not in json.dumps(plan)
    assert plan["kept_max"] == 10


def test_only_super_admins_handle_the_token(admin_client, release_out):
    assert admin_client.put(f"{URL}/github-token", json={"token": TOKEN}, headers=H).status_code == 403
    assert admin_client.delete(f"{URL}/github-token", headers=H).status_code == 403
