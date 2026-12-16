"""The installer's refresh_manager_permissions, run on its own against a throwaway manager.conf.

Asterisk runs a manager action only when the user's `write` holds the action's class. The trunk lookups behind
test calls and line alerts are `system`, which installs before 1.16.4 put under `read`, where it does nothing."""
import subprocess
from pathlib import Path

INSTALLER = Path(__file__).parent.parent / "scripts" / "install.sh"
MARK = "Written by Keevah's installer (scripts/install.sh)"

OLD = f"""; {MARK} from asterisk/manager.conf.example.
[general]
enabled = yes

[keevah]
secret = s3cret
read = call,system
write = call,originate
"""


def refresh(tmp_path, text):
    """Run the function with the installer's helpers stubbed; return the file after and what it printed."""
    conf = tmp_path / "manager.conf"
    conf.write_text(text)
    body = INSTALLER.read_text().split("\nrefresh_manager_permissions() {\n", 1)[1].split("\n}\n", 1)[0]
    script = f"""
MARK="{MARK}"
AST_ETC="{tmp_path.as_posix()}"
put() {{ cat >"$1"; }}
ok() {{ echo "ok: $*"; }}
warn() {{ echo "warn: $*"; }}
asterisk() {{ echo "asterisk $*" >>"$AST_ETC/ran"; }}
refresh_manager_permissions() {{
{body}
}}
refresh_manager_permissions
"""
    run = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
    ran = tmp_path / "ran"
    return conf.read_text(), run.stdout + (ran.read_text() if ran.exists() else "")


def test_an_older_install_gets_system_under_write_and_the_manager_reloads(tmp_path):
    after, said = refresh(tmp_path, OLD)
    lines = after.splitlines()
    assert "write = call,originate,system,reporting" in lines and "read = call" in lines
    assert "secret = s3cret" in lines  # the rest is kept
    assert "asterisk -rx manager reload" in said and "ok:" in said


def test_an_install_with_system_gets_reporting_for_meeting_rooms(tmp_path):
    before = OLD.replace("read = call,system", "read = call").replace("call,originate\n", "call,originate,system\n")
    after, said = refresh(tmp_path, before)
    assert "write = call,originate,system,reporting" in after.splitlines()
    assert "asterisk -rx manager reload" in said


def test_an_up_to_date_file_is_left_alone(tmp_path):
    current = OLD.replace("read = call,system", "read = call").replace("call,originate\n", "call,originate,system,reporting\n")
    after, said = refresh(tmp_path, current)
    assert after == current and said == ""


def test_a_file_the_installer_didnt_write_is_only_explained(tmp_path):
    theirs = OLD.split("\n", 1)[1]
    after, said = refresh(tmp_path, theirs)
    assert after == theirs
    assert "warn:" in said and "write = call,originate,system,reporting" in said
    assert "asterisk -rx manager reload" not in said  # nothing changed, so nothing to reload


def test_the_example_needs_no_refresh(tmp_path):
    example = (Path(__file__).parent.parent / "asterisk" / "manager.conf.example").read_text()
    after, said = refresh(tmp_path, f"; {MARK} from asterisk/manager.conf.example.\n{example}")
    assert said == ""
