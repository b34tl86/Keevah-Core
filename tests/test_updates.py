"""Updates from the dashboard: which releases are newer, what's in them, and how a request reaches the updater."""
import json
import subprocess
from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from backend.models import AuditEvent, SystemSetting
from backend.services import updates

NOW = datetime(2026, 11, 5, 12, 0)

CHANGELOG = """# Changelog

## [Unreleased]

### Added

- Something not yet released.

## [1.5.0] - 2026-11-20

Updates from the dashboard.

### Added

- **An Updates section.**

## [1.4.0] - 2026-11-05

### Added

- **Staff.**

## [1.3.0] - 2026-10-30

- Older.
"""


# ------------------------------------------------------------------ versions and notes


def test_versions_are_compared_as_numbers():
    assert updates.parse_version("v1.10.0") > updates.parse_version("v1.9.0")
    assert updates.parse_version("1.4.0") == (1, 4, 0)
    for junk in ("v1.4", "v1.4.0-rc.1", "1.4.0+build", "latest", "", None):
        assert updates.parse_version(junk) is None


def test_only_newer_full_releases_are_offered_newest_first():
    tags = ["v1.3.0", "v1.4.0", "v1.5.0-rc.1", "v1.10.0", "v1.9.2", "nightly", "v2.0"]
    assert updates.newer_releases(tags, "1.4.0") == ["v1.10.0", "v1.9.2"]
    assert updates.newer_releases(tags, "1.10.0") == []


def test_the_notes_are_the_sections_after_the_installed_version():
    notes = updates.release_notes(CHANGELOG, "1.3.0", "1.5.0")
    assert [(n["version"], n["date"]) for n in notes] == [("1.5.0", "2026-11-20"), ("1.4.0", "2026-11-05")]
    assert notes[0]["body"].startswith("Updates from the dashboard.")
    assert "**An Updates section.**" in notes[0]["body"]
    assert "not yet released" not in json.dumps(notes)
    assert updates.release_notes(CHANGELOG, "1.4.0", "1.5.0")[0]["version"] == "1.5.0"
    assert len(updates.release_notes(CHANGELOG, "1.4.0", "1.5.0")) == 1


# ------------------------------------------------------------------ git


def test_tags_come_from_git(monkeypatch):
    out = ("ae99\trefs/tags/v1.3.0\n16da\trefs/tags/v1.4.0\nffff\trefs/tags/not-a-version\n")
    seen = []
    monkeypatch.setattr(updates, "run_git", lambda *args, **kw: seen.append(args) or out)
    assert updates.list_tags() == ["v1.3.0", "v1.4.0", "not-a-version"]
    assert seen == [("ls-remote", "--tags", "--refs", "origin")]


def test_git_that_hangs_or_fails_is_said_plainly(monkeypatch):
    def timeout(*_a, **_kw):
        raise subprocess.TimeoutExpired("git", 20)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(updates.UpdateError, match="Couldn't reach GitHub"):
        updates.list_tags()

    def failed(*_a, **_kw):
        raise subprocess.CalledProcessError(128, "git", stderr="fatal: unable to access: Could not resolve host")

    monkeypatch.setattr(subprocess, "run", failed)
    with pytest.raises(updates.UpdateError, match="Couldn't reach GitHub"):
        updates.list_tags()


@pytest.mark.parametrize("stderr", [
    "fatal: could not read Username for 'https://github.com': terminal prompts disabled",
    "remote: Repository not found.\nfatal: repository 'https://github.com/b34tl86/Keevah-Core/' not found",
    "remote: Invalid username or password.\nfatal: Authentication failed for 'https://github.com/...'",
    "fatal: unable to access '...': The requested URL returned error: 403",
])
def test_github_turning_the_server_away_points_at_the_token(monkeypatch, stderr):
    def refused(*_a, **_kw):
        raise subprocess.CalledProcessError(128, "git", stderr=stderr)

    monkeypatch.setattr(subprocess, "run", refused)
    with pytest.raises(updates.UpdateError) as without:
        updates.list_tags()
    assert str(without.value) == updates.NO_ACCESS and "private" in updates.NO_ACCESS
    with pytest.raises(updates.UpdateError) as with_token:
        updates.list_tags("ghp_" + "a" * 36)
    assert str(with_token.value) == updates.TOKEN_REFUSED


def test_the_token_reaches_git_only_through_its_environment(monkeypatch):
    token = "github_pat_" + "A1b2" * 10
    calls = []
    monkeypatch.setenv(updates.TOKEN_ENV, "inherited-never-used")
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: calls.append((args, kw["env"]))
                        or subprocess.CompletedProcess(args, 0, "", ""))
    updates.run_git("ls-remote", "origin", token=token)
    args, env = calls[0]
    assert token not in " ".join(args)
    assert env[updates.TOKEN_ENV] == token and env["GIT_TERMINAL_PROMPT"] == "0"
    assert "credential.helper=" in args  # the server's own helpers are dropped first

    updates.run_git("status")
    args, env = calls[1]
    assert updates.TOKEN_ENV not in env and not any("credential" in a for a in args)
    assert env["GIT_TERMINAL_PROMPT"] == "0"


@pytest.mark.skipif(not __import__("shutil").which("git"), reason="needs git")
def test_the_credential_helper_hands_git_the_token(tmp_path):
    """Real git: what it would send GitHub, and nothing for another host."""
    token = "ghp_" + "Z9" * 18
    env = {"PATH": __import__("os").environ["PATH"], "HOME": str(tmp_path), updates.TOKEN_ENV: token,
           "GIT_TERMINAL_PROMPT": "0"}
    helper = ["-c", "credential.helper=", "-c", f"credential.https://github.com.helper={updates._HELPER}"]

    def fill(host):
        return subprocess.run(["git", *helper, "credential", "fill"], input=f"protocol=https\nhost={host}\n\n",
                              env=env, cwd=tmp_path, capture_output=True, text=True, timeout=10)

    github = fill("github.com")
    assert github.returncode == 0
    assert "username=x-access-token" in github.stdout and f"password={token}" in github.stdout
    assert token not in fill("example.com").stdout


def test_the_token_is_kept_encrypted_and_shown_only_by_its_last_four(db, super_admin):
    token = "ghp_" + "k" * 32 + "WXYZ"
    assert updates.token_state(db) == {"configured": False, "last4": None}
    updates.save_token(db, token, super_admin)
    db.commit()
    assert token not in json.dumps(db.get(SystemSetting, updates.TOKEN_SETTING).value)
    assert updates.stored_token(db) == token
    assert updates.token_state(db) == {"configured": True, "last4": "WXYZ"}
    assert updates.remove_token(db) is True
    db.commit()
    assert updates.stored_token(db) == "" and updates.remove_token(db) is False


def test_the_check_uses_the_saved_token(db, super_admin, monkeypatch, update_dir):
    token = "ghp_" + "t" * 36
    updates.save_token(db, token, super_admin)
    db.commit()
    seen = []
    monkeypatch.setattr(updates, "installed_version", lambda: "1.4.0")
    monkeypatch.setattr(updates, "list_tags", lambda token="": seen.append(("tags", token)) or ["v1.5.0"])
    monkeypatch.setattr(updates, "changelog_at", lambda tag, token="": seen.append((tag, token)) or CHANGELOG)
    assert updates.check(db, now=NOW)["latest"] == "1.5.0"
    assert seen == [("tags", token), ("v1.5.0", token)]


def test_git_never_runs_hooks(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: calls.append(args) or subprocess.CompletedProcess(args, 0, "", ""))
    updates.run_git("status")
    assert calls[0][:3] == ["git", "-c", "core.hooksPath=/dev/null"]


# ------------------------------------------------------------------ the folder shared with the updater


@pytest.fixture
def update_dir(tmp_path, monkeypatch):
    (tmp_path / "request").mkdir()
    monkeypatch.setattr(updates.settings, "update_dir", str(tmp_path))
    return tmp_path


def test_updates_are_available_only_where_the_installer_set_them_up(tmp_path, monkeypatch):
    monkeypatch.setattr(updates.settings, "update_dir", "")
    assert not updates.available()
    monkeypatch.setattr(updates.settings, "update_dir", str(tmp_path))
    assert not updates.available()  # no request folder
    (tmp_path / "request").mkdir()
    assert updates.available()


def test_a_request_is_written_whole_and_read_back(update_dir):
    updates.write_request("v1.5.0", 7, NOW)
    assert json.loads((update_dir / "request" / "update.json").read_text()) == {
        "tag": "v1.5.0", "requested_by": 7, "at": "2026-11-05T12:00:00",
    }
    assert updates.pending_request()["tag"] == "v1.5.0"
    assert [p.name for p in (update_dir / "request").iterdir()] == ["update.json"]  # no temp file left


def test_a_request_is_never_written_through_a_link(tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / "updates").mkdir()
    (tmp_path / "updates" / "request").symlink_to(elsewhere, target_is_directory=True)
    monkeypatch.setattr(updates.settings, "update_dir", str(tmp_path / "updates"))
    with pytest.raises(updates.UpdateError):
        updates.write_request("v1.5.0", 7, NOW)
    assert not list(elsewhere.iterdir())


def test_the_updaters_status_and_log_are_read_safely(update_dir):
    assert updates.read_run() is None
    (update_dir / "status.json").write_text("{not json")
    assert updates.read_run() is None
    (update_dir / "status.json").write_text(json.dumps({"id": "r1", "step": "installing", "outcome": None}))
    assert updates.read_run()["step"] == "installing"
    (update_dir / "update.log").write_text("".join(f"line {i}\n" for i in range(100)))
    assert updates.log_tail(3) == ["line 97", "line 98", "line 99"]


# ------------------------------------------------------------------ starting, scheduling, recording


@pytest.fixture
def factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def no_backups(monkeypatch):
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: False)


def _audits(db, prefix="system.update"):
    db.expire_all()
    return [(e.action, e.details) for e in db.query(AuditEvent).order_by(AuditEvent.id) if e.action.startswith(prefix)]


def test_starting_writes_the_request_once_the_backup_is_done(db, factory, super_admin, update_dir, monkeypatch):
    order = []
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: True)
    monkeypatch.setattr(updates.backups, "run_backup",
                        lambda *a, **kw: order.append("backup") or updates.backups.BackupResult(
                            ok=True, at=NOW, size_bytes=1, name="b", detail="ok"))
    real_write = updates.write_request
    monkeypatch.setattr(updates, "write_request", lambda *a: order.append("request") or real_write(*a))

    updates.start(db, super_admin, "v1.5.0", now=NOW)
    updates.prepare(factory, "v1.5.0", super_admin.id, NOW)

    assert order == ["backup", "request"]
    assert updates.pending_request()["requested_by"] == super_admin.id
    assert _audits(db) == [("system.update_started", {"from": updates.installed_version(), "to": "1.5.0",
                                                     "trigger": "requested", "backup": "location"})]


def test_a_failed_backup_stops_the_update(db, factory, super_admin, update_dir, monkeypatch):
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: True)
    monkeypatch.setattr(updates.backups, "run_backup", lambda *a, **kw: updates.backups.BackupResult(
        ok=False, at=NOW, size_bytes=None, name=None, detail="The backup folder is full."))

    updates.start(db, super_admin, "v1.5.0", now=NOW)
    updates.prepare(factory, "v1.5.0", super_admin.id, NOW)

    assert updates.pending_request() is None
    db.expire_all()
    preparing = updates.read_state(db)["preparing"]
    assert preparing["error"] == "The backup failed, so nothing was changed: The backup folder is full."
    assert _audits(db)[-1][0] == "system.update_failed"


def test_a_due_schedule_starts_and_a_late_one_is_missed(db, factory, super_admin, update_dir, no_backups):
    updates.schedule(db, super_admin, "v1.5.0", NOW + timedelta(hours=1), now=NOW)
    updates.tick(factory, NOW + timedelta(minutes=30))
    assert updates.pending_request() is None  # not yet

    updates.tick(factory, NOW + timedelta(hours=1, minutes=1))
    assert updates.pending_request()["tag"] == "v1.5.0"
    db.expire_all()
    assert updates.read_state(db)["scheduled"] is None
    assert [a for a, _ in _audits(db)] == ["system.update_scheduled", "system.update_started"]

    (update_dir / "request" / "update.json").unlink()
    updates.schedule(db, super_admin, "v1.5.0", NOW + timedelta(hours=2), now=NOW)
    updates.tick(factory, NOW + timedelta(hours=2, minutes=11))  # the server was off at its time
    assert updates.pending_request() is None
    db.expire_all()
    assert updates.read_state(db)["scheduled"] is None
    assert _audits(db)[-1][0] == "system.update_missed"


def test_cancelling_clears_the_schedule(db, super_admin, update_dir):
    assert updates.cancel(db, super_admin) is False
    updates.schedule(db, super_admin, "v1.5.0", NOW + timedelta(hours=1), now=NOW)
    assert updates.cancel(db, super_admin) is True
    assert updates.read_state(db)["scheduled"] is None
    assert _audits(db)[-1][0] == "system.update_cancelled"


@pytest.mark.parametrize(("outcome", "action"), [("succeeded", "system.update_succeeded"),
                                                 ("rolled_back", "system.update_rolled_back"),
                                                 ("failed", "system.update_failed")])
def test_each_finished_run_is_audited_once(db, factory, super_admin, update_dir, outcome, action):
    run = {"id": "20261105T120000Z", "from": "1.4.0", "to": "1.5.0", "requested_by": super_admin.id,
           "step": "done", "outcome": outcome, "detail": "x"}
    (update_dir / "status.json").write_text(json.dumps(run))
    updates.tick(factory, NOW)
    updates.tick(factory, NOW + timedelta(seconds=30))
    assert [a for a, _ in _audits(db)] == [action]
    assert _audits(db)[0][1]["from"] == "1.4.0" and _audits(db)[0][1]["to"] == "1.5.0"


def test_a_request_the_updater_never_picks_up_is_reported(db, factory, super_admin, update_dir, no_backups):
    updates.start(db, super_admin, "v1.5.0", now=NOW)
    updates.prepare(factory, "v1.5.0", super_admin.id, NOW)
    updates.tick(factory, NOW + timedelta(minutes=6))
    db.expire_all()
    assert "didn't start" in updates.read_state(db)["preparing"]["error"]


def test_an_updater_that_started_in_the_same_second_is_not_reported_as_never_starting(
        db, factory, super_admin, update_dir, no_backups):
    # The updater writes its start to the second; the request carries fractions of one.
    asked = NOW + timedelta(seconds=5, microseconds=600_000)
    updates.start(db, super_admin, "v1.5.0", now=asked)
    updates.prepare(factory, "v1.5.0", super_admin.id, asked)
    (update_dir / "status.json").write_text(json.dumps(
        {"id": "20261105T120005Z", "step": "installing", "outcome": None, "started_at": "2026-11-05T12:00:05"}))
    updates.tick(factory, asked + timedelta(minutes=6))
    db.expire_all()
    assert updates.read_state(db)["preparing"] is None


def test_an_earlier_run_does_not_count_as_the_updater_starting(db, factory, super_admin, update_dir, no_backups):
    (update_dir / "status.json").write_text(json.dumps(
        {"id": "20261105T115900Z", "step": "done", "outcome": "succeeded", "started_at": "2026-11-05T11:59:00"}))
    updates.start(db, super_admin, "v1.5.0", now=NOW)
    updates.prepare(factory, "v1.5.0", super_admin.id, NOW)
    updates.tick(factory, NOW + timedelta(minutes=6))
    db.expire_all()
    assert "didn't start" in updates.read_state(db)["preparing"]["error"]


def test_the_check_is_stored_with_the_notes(db, monkeypatch, update_dir):
    monkeypatch.setattr(updates, "installed_version", lambda: "1.3.0")
    monkeypatch.setattr(updates, "list_tags", lambda token="": ["v1.3.0", "v1.4.0", "v1.5.0"])
    monkeypatch.setattr(updates, "changelog_at", lambda tag, token="": CHANGELOG)
    result = updates.check(db, now=NOW)
    assert result["ok"] and result["latest"] == "1.5.0"
    assert [n["version"] for n in result["notes"]] == ["1.5.0", "1.4.0"]
    assert db.get(SystemSetting, updates.STATE_KEY).value["check"]["latest"] == "1.5.0"

    def unreachable(token=""):
        raise updates.UpdateError("Couldn't reach GitHub.")

    monkeypatch.setattr(updates, "list_tags", unreachable)
    result = updates.check(db, now=NOW + timedelta(days=1))
    assert not result["ok"] and result["error"] == "Couldn't reach GitHub."
    # What was found last time is kept, so the page can still offer it.
    assert result["latest"] == "1.5.0" and result["last_ok_at"] == NOW.isoformat()


# ------------------------------------------------------------------ back up first (#31)


def _ok_backup(calls, *, download=False, saved=True):
    def run_backup(*_a, **kw):
        calls.append(kw)
        return updates.backups.BackupResult(ok=True, at=NOW, size_bytes=10, name="keevah-20261105T120000Z.tar.gz.age",
                                            detail="ok", where="the backup folder /b", sha256="abc",
                                            download=download, saved=saved)
    return run_backup


def test_a_backup_to_the_location_is_labelled_and_kept(db, factory, super_admin, update_dir, monkeypatch):
    calls = []
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: True)
    monkeypatch.setattr(updates.backups, "run_backup", _ok_backup(calls))
    updates.start(db, super_admin, "v1.5.0", now=NOW, backup={"mode": "location"})
    updates.prepare(factory, "v1.5.0", super_admin.id, NOW)

    manual = calls[0]["manual"]
    assert (manual.destination, manual.label, manual.keep) == ("location", "Before update to 1.5.0", True)
    assert calls[0]["trigger"] == "update"
    assert updates.pending_request()["tag"] == "v1.5.0"
    db.expire_all()
    state = updates.read_state(db)
    assert state["preparing"]["step"] == "waiting"
    assert state["backup_for"]["label"] == "Before update to 1.5.0"
    assert state["backup_for"]["where"] == "the backup folder /b" and state["backup_for"]["download"] is None


def test_a_backup_to_download_pauses_the_update_until_it_is_downloaded(db, factory, super_admin, update_dir,
                                                                        monkeypatch):
    calls = []
    waiting = {"keevah-20261105T120000Z.tar.gz.age"}
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: False)
    monkeypatch.setattr(updates.backups, "run_backup", _ok_backup(calls, download=True, saved=False))
    monkeypatch.setattr(updates.backups, "waiting_download", lambda name: update_dir if name in waiting else None)
    updates.start(db, super_admin, "v1.5.0", now=NOW, backup={"mode": "download", "recipient": "age1xyz"})
    updates.prepare(factory, "v1.5.0", super_admin.id, NOW)

    assert calls[0]["manual"].destination == "download" and calls[0]["recipient"] == "age1xyz"
    assert updates.pending_request() is None
    db.expire_all()
    assert updates.read_state(db)["preparing"]["step"] == "download"
    assert updates.busy(updates.read_state(db))

    with pytest.raises(updates.UpdateError, match="Download the backup first"):
        updates.continue_update(db, super_admin, NOW)
    waiting.clear()  # downloaded: the file is removed once it's been sent
    updates.continue_update(db, super_admin, NOW + timedelta(minutes=2))
    assert updates.pending_request()["tag"] == "v1.5.0"
    assert updates.read_state(db)["preparing"]["step"] == "waiting"


def test_a_backup_not_downloaded_within_the_hour_stops_the_update(db, factory, super_admin, update_dir, monkeypatch):
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: False)
    monkeypatch.setattr(updates.backups, "run_backup", _ok_backup([], download=True, saved=False))
    updates.start(db, super_admin, "v1.5.0", now=NOW, backup={"mode": "download"})
    updates.prepare(factory, "v1.5.0", super_admin.id, NOW)
    updates.tick(factory, NOW + timedelta(minutes=61))
    db.expire_all()
    preparing = updates.read_state(db)["preparing"]
    assert preparing["step"] == "stopped" and "within an hour" in preparing["error"]
    assert updates.pending_request() is None


def test_an_update_waiting_for_its_download_can_be_cancelled(db, factory, super_admin, update_dir, monkeypatch):
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: False)
    monkeypatch.setattr(updates.backups, "run_backup", _ok_backup([], download=True, saved=False))
    assert updates.cancel_preparing(db, super_admin) is False
    updates.start(db, super_admin, "v1.5.0", now=NOW, backup={"mode": "download"})
    updates.prepare(factory, "v1.5.0", super_admin.id, NOW)
    db.expire_all()
    assert updates.cancel_preparing(db, super_admin) is True
    assert updates.read_state(db)["preparing"] is None and not updates.busy(updates.read_state(db))
    assert _audits(db)[-1][0] == "system.update_cancelled"


def test_no_backup_takes_none(db, factory, super_admin, update_dir, monkeypatch):
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: True)
    monkeypatch.setattr(updates.backups, "run_backup", lambda *a, **kw: pytest.fail("no backup was wanted"))
    updates.start(db, super_admin, "v1.5.0", now=NOW, backup={"mode": "none"})
    updates.prepare(factory, "v1.5.0", super_admin.id, NOW)
    assert updates.pending_request()["tag"] == "v1.5.0"
    db.expire_all()
    assert updates.read_state(db)["backup_for"] is None


def test_a_schedule_booked_without_backups_takes_one_if_they_are_set_up_by_then(db, factory, super_admin,
                                                                                 update_dir, monkeypatch):
    calls = []
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: False)
    updates.schedule(db, super_admin, "v1.5.0", NOW + timedelta(hours=3), now=NOW,
                     backup={"mode": "none", "if_set_up": True})
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: True)
    monkeypatch.setattr(updates.backups, "run_backup", _ok_backup(calls))
    updates.tick(factory, NOW + timedelta(hours=3, seconds=10))
    assert calls and calls[0]["manual"].keep
    assert updates.pending_request()["tag"] == "v1.5.0"


def test_backups_gone_by_a_scheduled_update_stop_it(db, factory, super_admin, update_dir, monkeypatch):
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: True)
    updates.schedule(db, super_admin, "v1.5.0", NOW + timedelta(hours=3), now=NOW, backup={"mode": "location"})
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: False)
    updates.tick(factory, NOW + timedelta(hours=3, seconds=10))
    assert updates.pending_request() is None
    db.expire_all()
    assert "Backups aren't set up" in updates.read_state(db)["preparing"]["error"]


def test_a_scheduled_update_is_reminded_once_an_hour_before(db, factory, super_admin, update_dir, monkeypatch):
    from backend.services import notifications

    sent = []
    monkeypatch.setattr(notifications, "notify_operators", lambda _db, notice: sent.append(notice) or [])
    monkeypatch.setattr(updates.backups, "configured", lambda _db=None: False)
    updates.schedule(db, super_admin, "v1.5.0", NOW + timedelta(hours=5), now=NOW,
                     backup={"mode": "none", "if_set_up": True})
    updates.tick(factory, NOW + timedelta(hours=3))
    assert sent == []
    updates.tick(factory, NOW + timedelta(hours=4, minutes=1))
    updates.tick(factory, NOW + timedelta(hours=4, minutes=2))
    assert len(sent) == 1
    assert sent[0].severity == "warning"
    assert any("no backup will be taken" in line for line in sent[0].lines)


def test_a_schedule_booked_within_the_hour_is_not_reminded(db, factory, super_admin, update_dir, monkeypatch):
    from backend.services import notifications

    sent = []
    monkeypatch.setattr(notifications, "notify_operators", lambda _db, notice: sent.append(notice) or [])
    updates.schedule(db, super_admin, "v1.5.0", NOW + timedelta(minutes=30), now=NOW, backup={"mode": "none"})
    updates.tick(factory, NOW + timedelta(minutes=10))
    assert sent == []


@pytest.mark.parametrize(("choice", "configured", "words"), [
    ({"mode": "location"}, True, "A full backup is taken first"),
    ({"mode": "none", "if_set_up": True}, True, "A full backup is taken first"),
    ({"mode": "none", "if_set_up": True}, False, "Backups aren't set up"),
    ({"mode": "none"}, True, "booked without one"),
])
def test_the_reminder_says_what_happens_about_the_backup(choice, configured, words):
    assert words in updates.backup_sentence(choice, configured, "the backup folder /b")
