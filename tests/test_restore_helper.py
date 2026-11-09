"""scripts/restore_helper.sh (root's keevah-restore), with stand-ins for systemctl, runuser, curl and the restore tool.

What's tested is the helper's own logic: the request read and removed, the services stopped and started in order,
the tool's outcome, and the rollback when Keevah doesn't come up. The real swap is scripts/restore_backup.py, tested
in test_backup*.py; real systemd isn't available here.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "restore_helper.sh"
pytestmark = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("flock") and shutil.which("python3")),
                                reason="needs bash, flock and python3")

STUB = """#!/usr/bin/env bash
echo "$(basename "$0") $*" >> "$CALLS"
"""
RUNUSER = STUB + """while [ "$1" != "--" ]; do shift; done; shift; exec "$@"
"""
CURL = STUB + """[ ! -f "$WORLD/down" ]
"""
TOOL = """#!/usr/bin/env bash
echo "tool $*" >> "$CALLS"
if [ "$3" = "--staged" ]; then
    status=""; prev=""
    for a in "$@"; do [ "$prev" = "--status" ] && status=$a; prev=$a; done
    if [ -f "$WORLD/tool-fails" ]; then
        echo '{"detail": "The database fails its integrity check. Everything was put back as it was."}' > "$status"
        exit 1
    fi
    echo '{"detail": "Restored the backup made 2026-11-09T02:30:00 UTC."}' > "$status"
fi
exit 0
"""


@pytest.fixture
def world(tmp_path):
    app, updates, bin_dir = tmp_path / "app", tmp_path / "updates", tmp_path / "bin"
    (app / "data" / "restore" / "staged").mkdir(parents=True)
    (app / ".venv" / "bin").mkdir(parents=True)
    (updates / "request").mkdir(parents=True)
    bin_dir.mkdir()
    for name, body in (("systemctl", STUB), ("runuser", RUNUSER), ("curl", CURL), ("sleep", STUB)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    (app / ".venv" / "bin" / "python").write_text(TOOL)
    (app / ".venv" / "bin" / "python").chmod(0o755)
    return {"app": app, "updates": updates, "bin": bin_dir, "tmp": tmp_path, "calls": tmp_path / "calls.log"}


def request(world, run_id="0123456789abcdef", by=7):
    (world["updates"] / "request" / "restore.json").write_text(json.dumps({"id": run_id, "requested_by": by,
                                                                            "staged": "/anywhere/else"}))


def run(world):
    env = {**os.environ, "KEEVAH_APP_DIR": str(world["app"]), "KEEVAH_UPDATE_DIR": str(world["updates"]),
           "KEEVAH_SERVICE_USER": "keevah", "PATH": f"{world['bin']}:{os.environ['PATH']}",
           "CALLS": str(world["calls"]), "WORLD": str(world["tmp"])}
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)


def status(world):
    return json.loads((world["updates"] / "restore-status.json").read_text())


def calls(world):
    lines = world["calls"].read_text().splitlines() if world["calls"].exists() else []
    return [line.split()[0] + " " + line.split()[1] for line in lines if not line.startswith(("curl", "sleep",
                                                                                               "runuser"))]


def test_nothing_asked_does_nothing(world):
    assert run(world).returncode == 0
    assert not (world["updates"] / "restore-status.json").exists() and calls(world) == []


def test_a_restore_stops_swaps_and_starts(world):
    request(world)
    assert run(world).returncode == 0
    assert not (world["updates"] / "request" / "restore.json").exists()
    assert calls(world) == ["systemctl stop", "tool -m", "systemctl start"]
    tool_line = next(line for line in world["calls"].read_text().splitlines() if line.startswith("tool"))
    staged = str(world["app"] / "data" / "restore" / "staged")
    assert f"--staged {staged}" in tool_line and "/anywhere/else" not in tool_line  # never the request's path
    assert "--by 7" in tool_line
    found = status(world)
    assert (found["id"], found["outcome"], found["requested_by"]) == ("0123456789abcdef", "succeeded", 7)
    assert "Restored the backup made" in found["detail"]


def test_a_failed_swap_starts_keevah_again_and_says_why(world):
    (world["tmp"] / "tool-fails").write_text("")
    request(world)
    assert run(world).returncode == 0
    assert calls(world) == ["systemctl stop", "tool -m", "systemctl start"]
    found = status(world)
    assert found["outcome"] == "failed" and "integrity check" in found["detail"]


def test_keevah_not_coming_up_rolls_back(world):
    (world["tmp"] / "down").write_text("")
    request(world)
    assert run(world).returncode == 0
    assert calls(world) == ["systemctl stop", "tool -m", "systemctl start", "systemctl stop", "tool -m",
                            "systemctl start"]
    assert "--rollback" in world["calls"].read_text().splitlines()[-2] or "--rollback" in world["calls"].read_text()
    assert status(world)["outcome"] == "rolled_back"


def test_a_bad_request_is_removed_and_ignored(world):
    (world["updates"] / "request" / "restore.json").write_text('{"id": "../../etc"}')
    assert run(world).returncode == 0
    assert not (world["updates"] / "request" / "restore.json").exists()
    assert calls(world) == []
