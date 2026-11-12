"""scripts/update.sh, run against throwaway repositories: a stub installer stands in for scripts/install.sh."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "update.sh"
pytestmark = pytest.mark.skipif(not (shutil.which("git") and shutil.which("bash") and shutil.which("flock")),
                                reason="needs git, bash and flock")

STUB_INSTALLER = """#!/usr/bin/env bash
cd "$(dirname "$0")/.."
sed -n 's/^version = "\\(.*\\)"$/\\1/p' pyproject.toml >> "$INSTALL_LOG"
echo "installer ran"
[ ! -f FAIL ]
"""


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def world(tmp_path):
    """An origin with v1.0.0, v1.1.0 and v1.2.0 (whose installer fails), and a server checkout on v1.0.0."""
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    git("init", "-q", "-b", "master", cwd=work)
    git("config", "user.email", "t@example.com", cwd=work)
    git("config", "user.name", "Test", cwd=work)
    (work / "scripts" / "install.sh").write_text(STUB_INSTALLER)
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        (work / "pyproject.toml").write_text(f'[project]\nname = "keevah"\nversion = "{version}"\n')
        if version == "1.2.0":
            (work / "FAIL").write_text("the installer fails on this release\n")
        git("add", "-A", cwd=work)
        git("commit", "-q", "-m", f"release: v{version}", cwd=work)
        git("tag", f"v{version}", cwd=work)
    origin = tmp_path / "origin.git"
    git("clone", "-q", "--bare", str(work), str(origin), cwd=tmp_path)
    app = tmp_path / "app"
    git("clone", "-q", str(origin), str(app), cwd=tmp_path)
    git("checkout", "-q", "--detach", "v1.0.0", cwd=app)
    updates = tmp_path / "updates"
    (updates / "request").mkdir(parents=True)
    return {"app": app, "updates": updates, "log": tmp_path / "installs.log", "tmp": tmp_path}


def request(world, tag="v1.1.0", by=7, **extra):
    (world["updates"] / "request" / "update.json").write_text(
        json.dumps({"tag": tag, "requested_by": by, "at": "x", **extra}))


def run(world, healthy=True):
    """The health check is stood in for: `healthy` False fails it."""
    env = {**os.environ, "KEEVAH_APP_DIR": str(world["app"]), "KEEVAH_UPDATE_DIR": str(world["updates"]),
           "KEEVAH_SERVICE_USER": "", "INSTALL_LOG": str(world["log"]),
           "KEEVAH_HEALTH_CMD": "true" if healthy else "false", "KEEVAH_RESTORE_TRIES": "1"}
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)


def history(world):
    path = world["updates"] / "history.json"
    return json.loads(path.read_text())["installs"] if path.exists() else []


def status(world):
    return json.loads((world["updates"] / "status.json").read_text())


def installs(world):
    return world["log"].read_text().split() if world["log"].exists() else []


def head_tag(world):
    return git("describe", "--tags", "--exact-match", cwd=world["app"])


def test_nothing_asked_does_nothing(world):
    assert run(world).returncode == 0
    assert not (world["updates"] / "status.json").exists()


def test_it_updates_to_a_newer_release(world):
    request(world, "v1.1.0", 7)
    assert run(world).returncode == 0
    assert head_tag(world) == "v1.1.0"
    assert installs(world) == ["1.1.0"]
    result = status(world)
    assert (result["from"], result["to"], result["requested_by"]) == ("1.0.0", "1.1.0", 7)
    assert (result["step"], result["outcome"]) == ("done", "succeeded") and result["finished_at"]
    assert not (world["updates"] / "request" / "update.json").exists()
    log = (world["updates"] / "update.log").read_text()
    assert "installer ran" in log and "Updated to 1.1.0." in log


def test_a_release_the_dashboard_already_fetched_installs_without_github(world):
    """A private repository: only the backend has the token, and it fetched the tag when it checked."""
    git("remote", "set-url", "origin", str(world["tmp"] / "unreachable.git"), cwd=world["app"])
    request(world, "v1.1.0")
    assert run(world).returncode == 0
    assert head_tag(world) == "v1.1.0" and status(world)["outcome"] == "succeeded"
    assert "Using the release the dashboard downloaded" in (world["updates"] / "update.log").read_text()


def test_a_failed_install_puts_the_old_version_back(world):
    request(world, "v1.2.0")
    run(world)
    assert installs(world) == ["1.2.0", "1.0.0"]
    assert head_tag(world) == "v1.0.0"
    assert status(world)["outcome"] == "rolled_back"


@pytest.mark.parametrize(("tag", "why"), [("v1.0.0", "isn't newer"), ("v0.9.0", "isn't newer"),
                                          ("v9.9.9", "Couldn't get the release v9.9.9"),
                                          ("master", "isn't a release"), ("v1.1.0; rm -rf /", "isn't a release")])
def test_only_a_newer_release_is_installed(world, tag, why):
    request(world, tag)
    assert run(world).returncode != 0
    assert why in status(world)["detail"]
    assert status(world)["outcome"] == "failed"
    assert head_tag(world) == "v1.0.0" and installs(world) == []


def test_local_changes_are_never_overwritten(world):
    (world["app"] / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n# edited on the server\n')
    request(world)
    run(world)
    assert "local changes" in status(world)["detail"]
    assert head_tag(world) == "v1.0.0" and installs(world) == []


def test_a_request_that_is_a_link_is_never_followed(world):
    secret = world["tmp"] / "secret.json"
    secret.write_text(json.dumps({"tag": "v1.1.0", "requested_by": 7}))
    (world["updates"] / "request" / "update.json").symlink_to(secret)
    assert run(world).returncode == 0
    assert not (world["updates"] / "status.json").exists()
    assert head_tag(world) == "v1.0.0" and installs(world) == []
    assert secret.exists()  # the link was removed, not what it pointed to
    assert not (world["updates"] / "request" / "update.json").is_symlink()


# ------------------------------------------------------------------ history, health and rolling back (#19)

INSTALLER = SCRIPT.parent / "install.sh"


def _seed(folder, version):
    """The installer's seed_history Python, run as the installer runs it."""
    text = INSTALLER.read_text()
    code = text.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    subprocess.run(["python3", "-I", "-", str(folder), version], input=code, text=True, check=True)
    return json.loads((folder / "history.json").read_text())["installs"]


def test_the_installer_starts_the_history_with_the_version_an_old_updater_is_leaving(tmp_path):
    (tmp_path / "status.json").write_text(json.dumps({"from": "1.14.2", "to": "1.15.0", "requested_by": 3,
                                                      "step": "installing", "outcome": None}))
    found = _seed(tmp_path, "1.15.0")
    assert [(i["version"], i["how"], i["by"]) for i in found] == [("1.14.2", "before", None), ("1.15.0", "update", 3)]


def test_the_installer_starts_the_history_on_a_new_server(tmp_path):
    assert [(i["version"], i["how"]) for i in _seed(tmp_path, "1.15.0")] == [("1.15.0", "install")]

BACKUP = "keevah-backup-20261105T120000Z.tar.gz.age"


def test_an_update_is_recorded_with_the_backup_taken_first(world):
    request(world, "v1.1.0", 7, backup=BACKUP)
    assert run(world).returncode == 0
    assert status(world)["action"] == "update"
    found = history(world)
    assert [(i["version"], i["how"]) for i in found] == [("1.0.0", "before"), ("1.1.0", "update")]
    assert found[1]["by"] == 7 and found[1]["backup"] == BACKUP and found[1]["at"]


def test_a_backup_name_that_isnt_one_is_left_out(world):
    request(world, "v1.1.0", 7, backup="../../etc/passwd")
    run(world)
    assert history(world)[-1]["backup"] is None


def test_an_update_that_fails_its_health_check_is_put_back_when_asked(world):
    request(world, "v1.1.0", auto_rollback=True)
    run(world, healthy=False)
    assert head_tag(world) == "v1.0.0" and installs(world) == ["1.1.0", "1.0.0"]
    result = status(world)
    assert result["outcome"] == "rolled_back" and "put back automatically" in result["detail"]
    assert [i["version"] for i in history(world)] == []  # nothing new was kept


def test_without_automatic_rollback_an_unhealthy_update_stays_and_says_so(world):
    request(world, "v1.1.0")
    run(world, healthy=False)
    assert head_tag(world) == "v1.1.0"
    result = status(world)
    assert result["outcome"] == "failed" and "didn't pass its health check" in result["detail"]
    assert history(world)[-1]["version"] == "1.1.0"  # installed: it can be rolled back from


def test_it_rolls_back_to_a_version_installed_before(world):
    request(world, "v1.1.0", 7)
    run(world)
    request(world, "v1.0.0", 8, action="rollback")
    assert run(world).returncode == 0
    assert head_tag(world) == "v1.0.0" and installs(world) == ["1.1.0", "1.0.0"]
    result = status(world)
    assert (result["action"], result["from"], result["to"], result["outcome"]) == ("rollback", "1.1.0", "1.0.0",
                                                                                    "succeeded")
    assert [(i["version"], i["how"], i["by"]) for i in history(world)][-1] == ("1.0.0", "rollback", 8)


@pytest.mark.parametrize(("tag", "why"), [("v1.0.0", "wasn't installed on this server before"),
                                          ("v1.2.0", "isn't older"), ("v1.1.0", "isn't older")])
def test_only_an_older_version_installed_before_is_rolled_back_to(world, tag, why):
    request(world, "v1.1.0")
    run(world)
    (world["updates"] / "history.json").write_text(json.dumps({"installs": [{"version": "1.1.0", "how": "update"}]}))
    request(world, tag, action="rollback")
    assert run(world).returncode != 0
    assert why in status(world)["detail"] and status(world)["outcome"] == "failed"
    assert head_tag(world) == "v1.1.0"


def test_a_rollback_that_fails_its_health_check_puts_the_newer_version_back(world):
    request(world, "v1.1.0")
    run(world)
    request(world, "v1.0.0", action="rollback")
    run(world, healthy=False)
    assert head_tag(world) == "v1.1.0"
    assert status(world)["outcome"] == "rolled_back"


def test_a_rollback_hands_the_backup_to_the_restore_helper(world):
    request(world, "v1.1.0")
    run(world)
    # The restore helper finished this one already (it runs on its own, from request/restore.json).
    (world["updates"] / "restore-status.json").write_text(json.dumps({"id": "ab" * 8, "outcome": "succeeded"}))
    request(world, "v1.0.0", action="rollback", restore="ab" * 8)
    assert run(world).returncode == 0
    handed = json.loads((world["updates"] / "request" / "restore.json").read_text())
    assert handed["id"] == "ab" * 8
    assert head_tag(world) == "v1.0.0" and status(world)["outcome"] == "succeeded"


def test_a_restore_that_fails_is_said_plainly(world):
    request(world, "v1.1.0")
    run(world)
    (world["updates"] / "restore-status.json").write_text(
        json.dumps({"id": "cd" * 8, "outcome": "failed", "detail": "The key doesn't open it."}))
    request(world, "v1.0.0", action="rollback", restore="cd" * 8)
    run(world)
    result = status(world)
    assert result["outcome"] == "failed"
    assert "the backup wasn't restored: The key doesn't open it." in result["detail"]
