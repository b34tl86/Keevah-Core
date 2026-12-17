"""scripts/fix-asterisk.sh, run against a throwaway Asterisk folder and a stand-in `asterisk` command.

It adds what meetings and warm transfers need to a hand-made Asterisk (the dialplan sections and the manager user's
write classes), keeps a copy of what it changes, and does nothing on a second run."""
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "fix-asterisk.sh"

FAKE_ASTERISK = """#!/bin/bash
case "$*" in
 "-rx core show version") echo "Asterisk 22";;
 "-rx module show like confbridge") echo "app_confbridge.so   Running";;
 "-rx dialplan reload") grep -q '^\\[keevah-meeting\\]' "$AST_ETC/extensions.conf" && touch "$AST_ETC/.loaded";;
 "-rx dialplan show keevah-meeting") [ -f "$AST_ETC/.loaded" ] && echo "[ Context 'keevah-meeting' ]" \\
    || echo "There is no existence of 'keevah-meeting' context";;
esac
"""

DIALPLAN = "[from-x]\nexten => _X!,1,Hangup()\n\n[ai-transfer]\nexten => _X!,1,Hangup()\n"
MANAGER = "[general]\nenabled = yes\n\n[keevah]\nsecret = s\nread = call\nwrite = call,originate\n"


def run(tmp_path, *args):
    etc = tmp_path / "etc"
    etc.mkdir(exist_ok=True)
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    fake = bindir / "asterisk"
    fake.write_text(FAKE_ASTERISK)
    fake.chmod(0o755)
    app = tmp_path / "app"
    (app / "scripts").mkdir(parents=True, exist_ok=True)
    (app / "asterisk").mkdir(exist_ok=True)
    shutil.copy(SCRIPT, app / "scripts" / "fix-asterisk.sh")
    shutil.copy(ROOT / "asterisk" / "extensions.conf.example", app / "asterisk" / "extensions.conf.example")
    for name, text in (("extensions.conf", DIALPLAN), ("manager.conf", MANAGER)):
        if not (etc / name).exists():
            (etc / name).write_text(text)
    env = {**os.environ, "AST_ETC": etc.as_posix(), "PATH": f"{bindir.as_posix()}:{os.environ['PATH']}"}
    done = subprocess.run(["bash", (app / "scripts" / "fix-asterisk.sh").as_posix(), *args], env=env,
                          capture_output=True, text=True)
    return done, etc


def test_check_reports_what_is_missing_and_changes_nothing(tmp_path):
    done, etc = run(tmp_path, "--check")
    assert done.returncode == 1
    assert "[keevah-meeting] is missing" in done.stdout and "reporting" in done.stdout
    assert (etc / "extensions.conf").read_text() == DIALPLAN and (etc / "manager.conf").read_text() == MANAGER


def test_it_adds_the_sections_and_permissions_and_keeps_copies(tmp_path):
    done, etc = run(tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    dialplan = (etc / "extensions.conf").read_text()
    assert dialplan.startswith(DIALPLAN)  # what was there is untouched
    assert dialplan.count("\n[keevah-meeting]\n") == 1 and dialplan.count("\n[keevah-consult]\n") == 1
    assert "exten => keeva,1" in dialplan and "meeting-notice" in dialplan
    assert "write = call,originate,system,reporting" in (etc / "manager.conf").read_text()
    assert len(list(etc.glob("extensions.conf.keevah-*"))) == 1 and len(list(etc.glob("manager.conf.keevah-*"))) == 1
    assert "Asterisk reloaded and shows [keevah-meeting]" in done.stdout


def test_a_second_run_changes_nothing(tmp_path):
    run(tmp_path)
    etc = tmp_path / "etc"
    before = {p.name: p.read_text() for p in etc.iterdir() if p.is_file()}
    done, _ = run(tmp_path)
    assert done.returncode == 0 and "Nothing to fix" in done.stdout
    assert {p.name: p.read_text() for p in etc.iterdir() if p.is_file()} == before
