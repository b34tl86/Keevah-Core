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


def request(world, tag="v1.1.0", by=7):
    (world["updates"] / "request" / "update.json").write_text(json.dumps({"tag": tag, "requested_by": by, "at": "x"}))


def run(world):
    env = {**os.environ, "KEEVAH_APP_DIR": str(world["app"]), "KEEVAH_UPDATE_DIR": str(world["updates"]),
           "KEEVAH_SERVICE_USER": "", "INSTALL_LOG": str(world["log"])}
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)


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
