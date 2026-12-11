"""The packaged app's launcher (packaging/launcher.py): the parts that decide things, without starting anything.

The launcher is loaded from its file: packaging/ has no __init__.py on purpose (it would hide the `packaging` library
that pip and pytest use).
"""
import importlib.util
import io
import os
import socket
import stat
import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("keevah_launcher", ROOT / "packaging" / "launcher.py")
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="owner-only file modes are a POSIX idea")
ADMIN = {"GEMINI_API_KEY": "", "KEEVAH_ADMIN_EMAIL": "owner@example.com", "KEEVAH_ADMIN_NAME": "Sam Owner",
         "KEEVAH_ADMIN_PASSWORD": "Str0ng!Passphrase"}


# ------------------------------------------------------------------ the data folder


def test_the_data_folder_on_windows_is_in_local_app_data(tmp_path):
    local = tmp_path / "AppData" / "Local"
    assert launcher.default_data_dir("Windows", {"LOCALAPPDATA": str(local)}, tmp_path) == local / "Keevah"


def test_the_data_folder_on_windows_without_local_app_data_is_under_the_home_folder(tmp_path):
    assert launcher.default_data_dir("Windows", {}, tmp_path) == tmp_path / "AppData" / "Local" / "Keevah"


def test_the_data_folder_on_macos_is_in_application_support(tmp_path):
    expected = tmp_path / "Library" / "Application Support" / "Keevah"
    assert launcher.default_data_dir("Darwin", {"XDG_DATA_HOME": "/elsewhere"}, tmp_path) == expected


def test_the_data_folder_on_linux_follows_xdg_data_home(tmp_path):
    xdg = tmp_path / "xdg"
    assert launcher.default_data_dir("Linux", {"XDG_DATA_HOME": str(xdg)}, tmp_path) == xdg / "keevah"


@pytest.mark.parametrize("environ", [{}, {"XDG_DATA_HOME": ""}, {"XDG_DATA_HOME": "relative/path"}])
def test_the_data_folder_on_linux_is_local_share_without_a_usable_xdg_data_home(tmp_path, environ):
    # The XDG spec says a relative XDG_DATA_HOME is invalid and must be ignored.
    assert launcher.default_data_dir("Linux", environ, tmp_path) == tmp_path / ".local" / "share" / "keevah"


def test_data_dir_overrides_the_default(tmp_path):
    chosen = tmp_path / "somewhere"
    assert launcher.resolve_data_dir(str(chosen)) == chosen.resolve()
    assert launcher.resolve_data_dir(None) == launcher.default_data_dir(
        launcher.platform.system(), os.environ, Path.home())


# ------------------------------------------------------------------ the env file


def test_the_first_run_env_file_has_every_required_key(tmp_path):
    values = launcher.first_run_settings(tmp_path, "AIza-test-key")
    assert values["GEMINI_API_KEY"] == "AIza-test-key"
    assert len(values["JWT_SECRET_KEY"]) >= 32
    Fernet(values["DB_ENCRYPT_KEY"].encode())  # a real Fernet key, or this raises
    assert len(values["INTERNAL_API_SECRET"]) >= 16
    assert values["ENVIRONMENT"] == "production"
    assert values["DATABASE_URL"] == "sqlite:///" + (tmp_path / "keevah.db").as_posix()
    for key in ("KNOWLEDGE_DIR", "AI_NOTICE_DIR", "WAITING_AUDIO_DIR", "SCHEDULER_LOCK_FILE", "LOG_DIR"):
        assert Path(values[key]).is_absolute() and Path(values[key]).is_relative_to(tmp_path), key
    assert not any(key.startswith("SUPER_ADMIN") for key in values)  # the password is never written down


def test_each_first_run_makes_its_own_secrets(tmp_path):
    first, second = launcher.first_run_settings(tmp_path, ""), launcher.first_run_settings(tmp_path, "")
    for key in ("JWT_SECRET_KEY", "DB_ENCRYPT_KEY", "INTERNAL_API_SECRET"):
        assert first[key] != second[key]


def test_every_setting_with_a_relative_default_path_points_into_the_data_folder(tmp_path):
    """Guards settings added later: in the packaged app the Keevah folder is the read-only bundle."""
    from backend.config import Settings

    values = launcher.first_run_settings(tmp_path, "")
    for name, field in Settings.model_fields.items():
        default = field.default
        if not (name.endswith(("_dir", "_file")) and isinstance(default, str) and default):
            continue
        if Path(default).is_absolute():
            continue  # an absolute default isn't inside the Keevah folder
        assert Path(values[name.upper()]).is_relative_to(tmp_path), name


def test_the_env_file_is_read_back_by_the_app(tmp_path, monkeypatch):
    from backend.config import Settings

    data = tmp_path / "Application Support" / "Keevah"  # a space, as on a Mac
    data.mkdir(parents=True)
    values = launcher.first_run_settings(data, "AIza-test-key")
    path = data / "keevah.env"
    launcher.write_env_file(path, values)
    for key in values:  # the suite's own settings come from the environment, which would win over the file
        monkeypatch.delenv(key, raising=False)

    loaded = Settings(_env_file=path)
    assert loaded.gemini_api_key == "AIza-test-key"
    assert loaded.jwt_secret_key == values["JWT_SECRET_KEY"]
    assert loaded.db_encrypt_key == values["DB_ENCRYPT_KEY"]
    assert loaded.is_production
    assert Path(loaded.knowledge_dir) == data / "knowledge"
    assert Path(loaded.ai_notice_dir) == data / "ai-notice"
    assert Path(loaded.scheduler_lock_file) == data / "scheduler.lock"
    assert Path(loaded.log_dir) == data / "logs"
    assert loaded.database_url.endswith("Application Support/Keevah/keevah.db")


def test_awkward_characters_survive_the_env_file():
    from dotenv import dotenv_values

    values = {"A": 'C:\\new\\table, "quoted", it\'s # not a comment', "B": "C:/Users/O'Brien/AppData/Local/Keevah"}
    assert dotenv_values(stream=io.StringIO(launcher.env_file_text(values))) == values


def test_an_empty_gemini_key_is_written_as_empty(tmp_path, monkeypatch):
    from backend.config import Settings

    path = tmp_path / "keevah.env"
    values = launcher.first_run_settings(tmp_path, "")
    launcher.write_env_file(path, values)
    for key in values:
        monkeypatch.delenv(key, raising=False)
    assert Settings(_env_file=path).gemini_api_key == ""


@POSIX_ONLY
def test_the_env_file_is_owner_only(tmp_path):
    path = tmp_path / "keevah.env"
    launcher.write_env_file(path, launcher.first_run_settings(tmp_path, ""))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_an_existing_env_file_is_never_overwritten(tmp_path):
    path = tmp_path / "keevah.env"
    path.write_text("JWT_SECRET_KEY=the-one-that-signs-every-session\n")
    with pytest.raises(FileExistsError):
        launcher.write_env_file(path, launcher.first_run_settings(tmp_path, ""))
    assert path.read_text() == "JWT_SECRET_KEY=the-one-that-signs-every-session\n"


def test_setup_changes_only_the_gemini_key(tmp_path, monkeypatch):
    from backend.config import Settings

    path = tmp_path / "keevah.env"
    values = launcher.first_run_settings(tmp_path, "")
    launcher.write_env_file(path, values)
    launcher.set_env_value(path, "GEMINI_API_KEY", "AIza-new-key")
    for key in values:
        monkeypatch.delenv(key, raising=False)
    loaded = Settings(_env_file=path)
    assert loaded.gemini_api_key == "AIza-new-key"
    assert loaded.jwt_secret_key == values["JWT_SECRET_KEY"] and loaded.db_encrypt_key == values["DB_ENCRYPT_KEY"]
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_database_without_its_env_file_is_refused(tmp_path):
    """A new keevah.env would bring a new encryption key, and the data already saved could never be read again."""
    assert launcher.orphan_database_problem(tmp_path) is None
    (tmp_path / "keevah.db").write_bytes(b"")
    problem = launcher.orphan_database_problem(tmp_path)
    assert "keevah.db" in problem and "keevah.env" in problem


def test_the_services_read_keevah_env_and_not_what_the_shell_has_set(tmp_path, monkeypatch):
    """A GEMINI_API_KEY exported for other tools mustn't shadow the one keevah setup saved."""
    launcher.write_env_file(tmp_path / "keevah.env", launcher.first_run_settings(tmp_path, "AIza-saved"))
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-from-the-shell")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///elsewhere.db")
    monkeypatch.setenv("FASTAGI_PORT", "14573")  # not in keevah.env: still passed on
    monkeypatch.setenv("KEEVAH_ADMIN_PASSWORD", "Str0ng!Passphrase")

    env = launcher.service_environment(tmp_path, 8123, telephony=False)
    assert "GEMINI_API_KEY" not in env and "DATABASE_URL" not in env
    assert env["FASTAGI_PORT"] == "14573"
    assert env["KEEVAH_ENV_FILE"] == str(tmp_path / "keevah.env")
    assert env["BACKEND_URL"] == "http://127.0.0.1:8123"
    assert "KEEVAH_ADMIN_PASSWORD" not in env  # the first run's answers stay in the launcher


def test_a_setting_written_in_lower_case_in_keevah_env_still_wins(tmp_path, monkeypatch):
    """The app reads setting names in any case, so the comparison ignores case on both sides."""
    (tmp_path / "keevah.env").write_text('gemini_api_key="AIza-saved"\nexport Database_Url="sqlite:///here.db"\n')
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-from-the-shell")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///elsewhere.db")
    env = launcher.service_environment(tmp_path, 8123, telephony=False)
    assert "GEMINI_API_KEY" not in env and "DATABASE_URL" not in env


def test_keevah_env_wins_over_the_shell_in_the_launchers_own_process(tmp_path, monkeypatch):
    """The first run makes the database and the super admin in the launcher itself, so a setting keevah.env names
    must not stay in its environment either (it would win over the file there)."""
    values = launcher.first_run_settings(tmp_path, "AIza-saved")
    launcher.write_env_file(tmp_path / "keevah.env", values)
    for key in values:
        monkeypatch.setenv(key, "from-the-shell")  # monkeypatch puts the suite's own values back afterwards
    if os.name != "nt":
        monkeypatch.setenv("database_url", "sqlite:///lower-case.db")  # one name to POSIX, the same to the settings
    monkeypatch.setenv("FASTAGI_PORT", "14573")  # not in keevah.env: kept
    monkeypatch.setenv("KEEVAH_ENV_FILE", "")
    monkeypatch.chdir(tmp_path)

    launcher.use_data_dir(tmp_path)
    assert [key for key in os.environ if key.upper() in values] == []
    assert os.environ["FASTAGI_PORT"] == "14573"
    assert os.environ["KEEVAH_ENV_FILE"] == str(tmp_path / "keevah.env")


def test_a_shell_database_url_doesnt_redirect_the_first_run(tmp_path):
    """End to end, as a person runs it: `keevah setup --no-input` with a DATABASE_URL exported for something else.
    The database and its super admin belong in the data folder that keevah.env names, not where the shell points."""
    import sqlite3
    import subprocess

    data, elsewhere = tmp_path / "Keevah Data", tmp_path / "elsewhere.db"
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if key in os.environ}
    env.update(ADMIN, HOME=str(tmp_path), DATABASE_URL="sqlite:///" + elsewhere.as_posix())
    done = subprocess.run([sys.executable, str(ROOT / "packaging" / "launcher.py"), "setup", "--no-input",
                           "--data-dir", str(data)], cwd=tmp_path, env=env, capture_output=True, text=True,
                          timeout=180, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not elsewhere.exists()
    with sqlite3.connect(data / "keevah.db") as db:
        assert db.execute("SELECT email, role FROM users").fetchall() == [("owner@example.com", "super_admin")]


def _umask() -> int:
    mask = os.umask(0o077)
    os.umask(mask)
    return mask


@POSIX_ONLY
def test_everything_keevah_writes_in_an_existing_data_folder_is_owner_only(tmp_path):
    """Keevah makes a new data folder 700, but --data-dir may name one that exists already (755, say). The database
    it writes there holds every organisation's calls, so it must still be the owner's alone."""
    import subprocess

    data = tmp_path / "Existing"
    data.mkdir(mode=0o755)
    env = {key: os.environ[key] for key in ("PATH",) if key in os.environ}
    env.update(ADMIN, HOME=str(tmp_path))
    done = subprocess.run([sys.executable, str(ROOT / "packaging" / "launcher.py"), "setup", "--no-input",
                           "--data-dir", str(data)], cwd=tmp_path, env=env, capture_output=True, text=True,
                          timeout=180, check=False, umask=0o022)  # the usual umask of a person's shell
    assert done.returncode == 0, done.stdout + done.stderr
    written = {path.name: stat.S_IMODE(path.stat().st_mode) for path in data.rglob("*")}
    assert "keevah.db" in written
    assert {name: oct(mode) for name, mode in written.items() if mode & 0o077} == {}


@POSIX_ONLY
def test_a_browser_keevah_starts_keeps_the_persons_own_umask(monkeypatch):
    """On Linux xdg-open may start the browser as Keevah's child: its downloads mustn't become owner-only."""
    from types import SimpleNamespace

    class AtOnce:
        def __init__(self, target, args, daemon):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    seen = []
    monkeypatch.setattr(launcher, "threading", SimpleNamespace(Thread=AtOnce))
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: seen.append(_umask()))
    monkeypatch.setattr(launcher.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(launcher, "USER_UMASK", None)
    previous = os.umask(0o022)
    try:
        launcher.keep_files_private()
        assert _umask() == 0o077
        launcher.open_in_browser("http://127.0.0.1:8123")
    finally:
        os.umask(previous)
    assert seen == [0o022]


def test_the_first_run_env_file_turns_secure_cookies_off(tmp_path):
    """Packaged, Keevah is production over plain http on 127.0.0.1, where Safari may refuse Secure cookies."""
    assert launcher.first_run_settings(tmp_path, "")["COOKIE_SECURE"] == "false"
    lines = launcher.env_file_text(launcher.first_run_settings(tmp_path, "")).splitlines()
    comment = lines[lines.index('COOKIE_SECURE="false"') - 1]
    assert comment.startswith("#") and "true" in comment and "HTTPS" in comment


@pytest.mark.parametrize("started", [True, False])
def test_the_backend_is_told_whether_telephony_started(tmp_path, monkeypatch, started):
    """TELEPHONY_ENABLED follows this run, even when keevah.env (or the shell) says otherwise."""
    launcher.write_env_file(tmp_path / "keevah.env", launcher.first_run_settings(tmp_path, ""))
    (tmp_path / "keevah.env").write_text((tmp_path / "keevah.env").read_text() + 'TELEPHONY_ENABLED="%s"\n' % (not started))
    monkeypatch.setenv("TELEPHONY_ENABLED", str(not started).lower())
    env = launcher.service_environment(tmp_path, 8123, telephony=started)
    assert env["TELEPHONY_ENABLED"] == str(started).lower()


@pytest.mark.parametrize("flag, expected", [("--no-telephony", "false"), ("--telephony", "true")])
def test_a_run_passes_its_telephony_choice_to_the_services(tmp_path, monkeypatch, flag, expected):
    started = []
    monkeypatch.setattr(launcher, "start_service", lambda name, args, data_dir, env: started.append((name, env)) or object())
    monkeypatch.setattr(launcher, "wait_until_answering", lambda url, services: False)
    monkeypatch.setattr(launcher, "_one_stopped", lambda services, before_ready: 1)
    monkeypatch.setattr(launcher, "_stop_on_signals", lambda: None)
    launcher.run_services(tmp_path, 8123, telephony=flag == "--telephony", browser=False)
    assert started and all(env["TELEPHONY_ENABLED"] == expected for _, env in started)
    assert [name for name, _ in started] == (["backend", "telephony service"] if expected == "true" else ["backend"])


# ------------------------------------------------------------------ first run without questions


def test_no_input_reads_the_answers_from_the_environment():
    answers = launcher.answers_from_environment(ADMIN)
    assert answers.gemini_api_key == ""
    assert (answers.email, answers.name, answers.password) == ("owner@example.com", "Sam Owner", "Str0ng!Passphrase")


def test_no_input_names_everything_missing():
    environ = {"KEEVAH_ADMIN_NAME": "Sam Owner", "KEEVAH_ADMIN_PASSWORD": ""}
    with pytest.raises(launcher.SetupError) as caught:
        launcher.answers_from_environment(environ)
    message = str(caught.value)
    for name in ("GEMINI_API_KEY", "KEEVAH_ADMIN_EMAIL", "KEEVAH_ADMIN_PASSWORD"):
        assert name in message
    assert "KEEVAH_ADMIN_NAME" not in message


def test_no_input_allows_an_empty_gemini_key_but_not_a_missing_one():
    without = {key: value for key, value in ADMIN.items() if key != "GEMINI_API_KEY"}
    with pytest.raises(launcher.SetupError, match="GEMINI_API_KEY"):
        launcher.answers_from_environment(without)


def test_no_input_checks_the_password_against_the_apps_rules():
    with pytest.raises(launcher.SetupError, match="KEEVAH_ADMIN_PASSWORD.*at least 12 characters"):
        launcher.answers_from_environment({**ADMIN, "KEEVAH_ADMIN_PASSWORD": "Sh0rt!"})


def test_no_input_checks_the_email_address():
    with pytest.raises(launcher.SetupError, match="KEEVAH_ADMIN_EMAIL"):
        launcher.answers_from_environment({**ADMIN, "KEEVAH_ADMIN_EMAIL": "not-an-address"})


# ------------------------------------------------------------------ the port


def test_a_free_port_is_fine():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    assert launcher.port_problem("127.0.0.1", port) is None


def test_a_port_in_use_is_named_with_the_way_out():
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        port = holder.getsockname()[1]
        message = launcher.port_problem("127.0.0.1", port)
    assert str(port) in message and "--port" in message


def test_a_port_held_on_every_address_is_in_use_too():
    with socket.socket() as holder:
        holder.bind(("0.0.0.0", 0))
        holder.listen()
        port = holder.getsockname()[1]
        assert launcher.port_problem("127.0.0.1", port) is not None


# ------------------------------------------------------------------ the version


def test_version_prints_the_version(capsys):
    import tomllib

    expected = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    with pytest.raises(SystemExit) as stopped:
        launcher.main(["--version"])
    assert stopped.value.code == 0
    assert expected in capsys.readouterr().out


def test_the_bundle_folder_is_the_project_folder_when_run_from_source():
    assert launcher.bundle_dir() == ROOT
    assert not getattr(sys, "frozen", False)


# ------------------------------------------------------------------ stopping


@pytest.fixture
def _signals_restored():
    import signal

    names = [name for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK") if hasattr(signal, name)]
    saved = {name: signal.getsignal(getattr(signal, name)) for name in names}
    yield
    for name, handler in saved.items():
        signal.signal(getattr(signal, name), handler)


def test_sigint_stops_keevah_even_when_it_was_started_with_sigint_ignored(_signals_restored):
    """A shell script's `keevah &` starts it with SIGINT ignored; `kill -INT` must still stop it."""
    import signal

    signal.signal(signal.SIGINT, signal.SIG_IGN)
    launcher._stop_on_signals()
    with pytest.raises(KeyboardInterrupt):
        signal.raise_signal(signal.SIGINT)
    with pytest.raises(KeyboardInterrupt):
        signal.raise_signal(signal.SIGTERM)


@pytest.mark.skipif(not hasattr(__import__("signal"), "SIGHUP"), reason="no SIGHUP on Windows")
def test_closing_the_terminal_stops_keevah_unless_started_with_nohup(_signals_restored):
    import signal

    signal.signal(signal.SIGHUP, signal.SIG_DFL)
    launcher._stop_on_signals()
    with pytest.raises(KeyboardInterrupt):
        signal.raise_signal(signal.SIGHUP)

    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # nohup keevah: keep running when the terminal goes
    launcher._stop_on_signals()
    assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN


# ------------------------------------------------------------------ restores asked for in the dashboard


def restore_request(data_dir: Path, body: str) -> None:
    (data_dir / "restore").mkdir(parents=True, exist_ok=True)
    (data_dir / "restore" / "request.json").write_text(body)


def test_a_restore_request_is_read_once_and_only_when_it_is_ours(tmp_path):
    assert launcher.read_restore_request(tmp_path) is None
    restore_request(tmp_path, '{"id": "0123456789abcdef", "requested_by": 7, "staged": "/elsewhere"}')
    assert launcher.read_restore_request(tmp_path) == {"id": "0123456789abcdef", "requested_by": 7}
    assert launcher.read_restore_request(tmp_path) is None  # removed as it was read
    restore_request(tmp_path, '{"id": "../../etc"}')
    assert launcher.read_restore_request(tmp_path) is None
    assert not (tmp_path / "restore" / "request.json").exists()


class FakeTool:
    def __init__(self, code: int):
        self.code, self.argv, self.rolled_back = code, None, False

    def main(self, argv):
        self.argv = argv
        status = Path(argv[argv.index("--status") + 1])
        status.write_text('{"id": "0123456789abcdef", "step": "restored", "detail": "Restored."}')
        return self.code

    def rollback(self, journal):
        self.rolled_back = True


@pytest.mark.parametrize(("code", "answers", "outcome", "events"), [
    (0, True, "succeeded", ["stop", "start", "answering"]),
    (1, True, "failed", ["stop", "start"]),
    (0, False, "rolled_back", ["stop", "start", "answering", "stop", "start"]),
])
def test_the_launcher_restores_around_stopping_and_starting(tmp_path, monkeypatch, code, answers, outcome, events):
    import json

    tool = FakeTool(code)
    monkeypatch.setitem(sys.modules, "scripts.restore_backup", tool)
    import scripts

    monkeypatch.setattr(scripts, "restore_backup", tool, raising=False)
    (tmp_path / "restore").mkdir()
    seen = []
    result = launcher.restore_from_request(
        tmp_path, {"id": "0123456789abcdef", "requested_by": 7},
        stop=lambda: seen.append("stop"), start=lambda: seen.append("start"),
        answering=lambda: seen.append("answering") or answers)
    assert result == outcome and seen == events
    assert tool.argv[:2] == ["--staged", str(tmp_path / "restore" / "staged")] and "--by" in tool.argv
    assert tool.rolled_back is (outcome == "rolled_back")
    status = json.loads((tmp_path / "restore" / "status.json").read_text())
    assert status["outcome"] == outcome and status["step"] == "done"


def test_the_services_know_the_launcher_can_restore(tmp_path):
    env = launcher.service_environment(tmp_path, 8000, telephony=False)
    assert env["KEEVAH_LAUNCHER"] == "1"


# ------------------------------------------------------------------ uploaded fonts (#22)

def test_the_font_check_is_an_internal_command():
    assert "_fontcheck" in launcher.INTERNAL


def test_the_self_checks_font_goes_through_the_check():
    launcher.check_fonts()  # from source: the child is this Python, in isolated mode


def test_the_self_check_loads_the_guide():
    """About Keevah (#62): the manuals and the feature list ship in the bundle, and the help chat reads them."""
    launcher.check_guide()


@pytest.fixture
def bundled_guide(tmp_path, monkeypatch):
    """A stand-in bundle: write(admin sections, using sections, features?) lays out docs/ and backend/guide/ in it."""
    from backend.services import guide_corpus

    def manual(title: str, sections: int) -> str:
        return f"# {title}\n" + "".join(f"\n## {title} {n}\n\nText {n}.\n" for n in range(sections))

    def write(admin: int, using: int, features: str | None = '{"steps": [{"id": "a"}], "features": [{"id": "b"}]}'):
        (tmp_path / "docs").mkdir(exist_ok=True)
        (tmp_path / "docs" / "admin-and-settings.md").write_text(manual("Admin", admin), encoding="utf-8")
        (tmp_path / "docs" / "using-keevah.md").write_text(manual("Using", using), encoding="utf-8")
        if features is not None:
            (tmp_path / "backend" / "guide").mkdir(parents=True, exist_ok=True)
            (tmp_path / "backend" / "guide" / "features.json").write_text(features, encoding="utf-8")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    guide_corpus.load.cache_clear()
    yield write
    guide_corpus.load.cache_clear()


def test_the_self_check_passes_a_whole_bundled_guide(bundled_guide):
    bundled_guide(admin=6, using=6)
    launcher.check_guide()


def test_the_self_check_fails_with_too_few_sections(bundled_guide):
    bundled_guide(admin=4, using=4)
    with pytest.raises(AssertionError, match="the guide has 8 sections"):
        launcher.check_guide()


def test_the_self_check_fails_without_the_day_to_day_manual(bundled_guide):
    bundled_guide(admin=12, using=0)
    with pytest.raises(AssertionError, match="manuals"):
        launcher.check_guide()


def test_the_self_check_fails_without_the_feature_list(bundled_guide):
    bundled_guide(admin=6, using=6, features=None)
    with pytest.raises(AssertionError, match="feature list isn't in the bundle"):
        launcher.check_guide()


@pytest.mark.parametrize("features", ['{"steps": [], "features": [{"id": "b"}]}',
                                      '{"steps": [{"id": "a"}], "features": []}'])
def test_the_self_check_fails_with_an_empty_feature_list(bundled_guide, features):
    bundled_guide(admin=6, using=6, features=features)
    with pytest.raises(AssertionError, match="feature list is empty"):
        launcher.check_guide()


def test_the_self_check_runs_the_font_and_guide_checks(tmp_path, monkeypatch, capsys):
    """The package's self-check, from source, with a stand-in bundle (a built dashboard and pyproject.toml): it must
    call check_fonts and check_guide, or a package without uploaded fonts' modules or the guide would pass."""
    (tmp_path / "frontend" / "dist").mkdir(parents=True)
    (tmp_path / "frontend" / "dist" / "index.html").write_text("<!doctype html>", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_bytes((ROOT / "pyproject.toml").read_bytes())
    monkeypatch.setattr(launcher, "bundle_dir", lambda: tmp_path)
    called = []
    monkeypatch.setattr(launcher, "check_fonts", lambda: called.append("fonts"))
    monkeypatch.setattr(launcher, "check_guide", lambda: called.append("guide"))
    assert launcher.self_check([]) == 0
    assert called == ["fonts", "guide"]
    assert "Self-check passed" in capsys.readouterr().out


@POSIX_ONLY
def test_in_the_package_the_check_runs_as_keevah_fontcheck(tmp_path, monkeypatch):
    """A stand-in for the packaged `keevah` program (this launcher, run from source): brand_fonts starts it with
    `_fontcheck`, and the launcher hands that to font_check."""
    keevah = tmp_path / "keevah"
    keevah.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{ROOT / "packaging" / "launcher.py"}" "$@"\n')
    keevah.chmod(0o755)
    seen = tmp_path / "args"
    spy = tmp_path / "spy"  # records what it was started with, then runs the stand-in
    spy.write_text(f'#!/bin/sh\necho "$@" > "{seen}"\nexec "{keevah}" "$@"\n')
    spy.chmod(0o755)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(spy))
    launcher.check_fonts()
    assert seen.read_text().split() == ["_fontcheck", "variable"]
