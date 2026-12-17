"""Keevah's launcher: the `keevah` program in the downloadable packages (a Preview).

    keevah            start Keevah; the first run sets it up, then the dashboard opens in the browser
    keevah setup      set Keevah up without starting it, or change the Gemini API key
    keevah restore FILE [--apply]   check a backup and, with --apply, restore it (Keevah must be stopped)
    keevah --help     every option

Everything Keevah writes goes to the data folder (default_data_dir, or --data-dir). The program's own folder is only
read: in the package it is the bundle, which holds pyproject.toml and the built dashboard.

The launcher stays in charge while Keevah runs. It starts the backend, and the telephony service on Linux, as two
child processes, by running this same program again with an internal command (_backend, _telephony): a packaged app
has no `python -m`. The backend does the same to check an uploaded font in a child of its own (_fontcheck). Ctrl+C
stops both, and if either one stops, so does the other, as in scripts/run.sh.

A restore asked for in the dashboard (Settings → Backups) is written to <data folder>/restore/request.json. The
launcher looks for it every second while Keevah runs, and once before starting: it stops both services, swaps the
checked backup in (scripts/restore_backup.py), starts them again and, if the dashboard doesn't answer, puts the old
files back. How it went is in restore/status.json, which the dashboard reads.

This folder has no __init__.py on purpose: a package named `packaging` would hide the library of that name.
"""
import argparse
import getpass
import multiprocessing
import os
import platform
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

APP = "Keevah"
ENV_FILE = "keevah.env"
# A comment line written above a setting in a new keevah.env.
COMMENTS = {
    "COOKIE_SECURE": "# Keevah is served over plain http on this computer, so its cookies are not marked Secure. "
                     "Set this to true if you put it behind HTTPS.",
}
DATABASE_FILE = "keevah.db"
HOST = "127.0.0.1"
DEFAULT_PORT = 8000
STOP_TIMEOUT = 15  # seconds each service gets to finish before it is ended
# Read from the environment by a first run with --no-input. The Gemini key may be empty; the others may not.
NO_INPUT_VARIABLES = ("GEMINI_API_KEY", "KEEVAH_ADMIN_EMAIL", "KEEVAH_ADMIN_NAME", "KEEVAH_ADMIN_PASSWORD")
NO_GEMINI_KEY = ("No Gemini API key for now. The dashboard works without one, but Keevah can't answer calls until "
                 "you add it with: keevah setup")
USER_UMASK: int | None = None  # the person's own umask, set back for a browser Keevah starts (keep_files_private)


class SetupError(Exception):
    """Setting Keevah up can't go on; the message says why in plain words."""


# ------------------------------------------------------------------ where things are


def bundle_dir() -> Path:
    """The folder with pyproject.toml and frontend/dist: the bundle when packaged, the project folder otherwise."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def app_version() -> str:
    return tomllib.loads((bundle_dir() / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def default_data_dir(system: str, environ: Mapping[str, str], home: Path) -> Path:
    """Where Keevah keeps its settings and data on each system (`system` as platform.system() names it)."""
    if system == "Windows":
        local = environ.get("LOCALAPPDATA")
        return (Path(local) if local else home / "AppData" / "Local") / APP
    if system == "Darwin":
        return home / "Library" / "Application Support" / APP
    xdg = environ.get("XDG_DATA_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else home / ".local" / "share"  # relative: invalid (XDG)
    return base / APP.lower()


def resolve_data_dir(override: str | None) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    return default_data_dir(platform.system(), os.environ, Path.home())


def keep_files_private() -> None:
    """POSIX: everything Keevah writes is its owner's alone (umask 077): the database, keys, logs, recordings and
    documents. Keevah makes a new data folder 700, but --data-dir may name one that already exists and is open to
    others. Called at start-up; the services inherit it."""
    global USER_UMASK
    if os.name != "nt":
        USER_UMASK = os.umask(0o077)


def make_data_dir(data_dir: Path) -> None:
    if not data_dir.is_dir():
        data_dir.mkdir(parents=True)
        if os.name != "nt":
            data_dir.chmod(0o700)  # it holds the keys and every organisation's data


def _keys_in(env_file: Path) -> set[str]:
    """The settings keevah.env names, in upper case: the app reads a setting's name in any case."""
    lines = env_file.read_text(encoding="utf-8").splitlines() if env_file.is_file() else []
    names = (line.split("=", 1)[0].strip() for line in lines if "=" in line and not line.lstrip().startswith("#"))
    return {name.removeprefix("export ").strip().upper() for name in names}


def use_data_dir(data_dir: Path) -> None:
    """Every run: the app reads its settings from the data folder's keevah.env and works inside that folder.

    keevah.env decides in this process too, where the first run makes the database and the super admin: a setting
    the shell also has (a DATABASE_URL exported for another program) would otherwise win over the file, and the
    first run's database would land elsewhere. So every setting keevah.env names leaves this process's environment.
    """
    env_file = data_dir / ENV_FILE
    named = _keys_in(env_file)
    for key in [key for key in os.environ if key.upper() in named]:
        del os.environ[key]
    os.environ["KEEVAH_ENV_FILE"] = str(env_file)
    os.chdir(data_dir)


# ------------------------------------------------------------------ the env file


def first_run_settings(data_dir: Path, gemini_api_key: str) -> dict[str, str]:
    """keevah.env for a new install: new secrets, and every path inside the data folder (the bundle is read-only)."""
    from cryptography.fernet import Fernet

    def inside(*parts: str) -> str:
        return data_dir.joinpath(*parts).as_posix()  # forward slashes work on Windows too

    return {
        "GEMINI_API_KEY": gemini_api_key,
        "JWT_SECRET_KEY": secrets.token_urlsafe(48),
        "DB_ENCRYPT_KEY": Fernet.generate_key().decode(),
        "INTERNAL_API_SECRET": secrets.token_urlsafe(32),
        "ENVIRONMENT": "production",
        "COOKIE_SECURE": "false",
        "DATABASE_URL": "sqlite:///" + inside(DATABASE_FILE),
        "KNOWLEDGE_DIR": inside("knowledge"),
        "AI_NOTICE_DIR": inside("ai-notice"),
        "WAITING_AUDIO_DIR": inside("waiting-audio"),
        "RECORDINGS_DIR": inside("recordings"),
        "SCHEDULER_LOCK_FILE": inside("scheduler.lock"),
        "LOG_DIR": inside("logs"),
    }


def _quoted(value: str) -> str:
    """A double-quoted .env value: python-dotenv (pydantic-settings) reads backslash escapes inside one."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def env_file_text(values: Mapping[str, str]) -> str:
    lines = [
        "# Keevah's settings, made by its first run. Keep this file private: its keys protect your data.",
        "# Back it up together with keevah.db; without DB_ENCRYPT_KEY the saved data can't be read.",
        "# Change the Gemini API key with: keevah setup",
    ]
    for key, value in values.items():
        if key in COMMENTS:
            lines.append(COMMENTS[key])
        lines.append(f"{key}={_quoted(value)}")
    return "\n".join(lines) + "\n"


def _create_private(path: Path, text: str) -> None:
    """Writes a new file only its owner can read; FileExistsError if there is one already."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def write_env_file(path: Path, values: Mapping[str, str]) -> None:
    """Never replaces an existing keevah.env: it holds the keys the saved data was encrypted with."""
    _create_private(path, env_file_text(values))


def set_env_value(path: Path, key: str, value: str) -> None:
    """Changes one setting in keevah.env and leaves every other line as it was (keevah setup)."""
    new_line, found, lines = f"{key}={_quoted(value)}", False, []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.split("=", 1)[0].strip() == key:
            line, found = new_line, True
        lines.append(line)
    if not found:
        lines.append(new_line)
    part = path.with_name(path.name + ".part")
    part.unlink(missing_ok=True)
    _create_private(part, "\n".join(lines) + "\n")
    os.replace(part, path)


def orphan_database_problem(data_dir: Path) -> str | None:
    """A first run next to an existing database would make new keys, and the saved data could never be read."""
    if (data_dir / ENV_FILE).exists() or not (data_dir / DATABASE_FILE).exists():
        return None
    return (f"{data_dir / DATABASE_FILE} is there, but {ENV_FILE} isn't. Setting Keevah up again would make new keys "
            f"and that data could never be read. Put {ENV_FILE} back from a backup, or move {DATABASE_FILE} somewhere "
            "else to start afresh.")


# ------------------------------------------------------------------ answers for the first run


@dataclass
class Answers:
    gemini_api_key: str
    email: str
    name: str
    password: str = field(repr=False)


def check_gemini_key(value: str) -> str:
    key = value.strip()
    if any(c.isspace() or not c.isprintable() for c in key):
        raise ValueError("That doesn't look like an API key: it has spaces or hidden characters in it")
    return key


def _pydantic_message(exc: Exception) -> str:
    message = exc.errors()[0]["msg"]
    return message.removeprefix("value is not a valid email address: ").removeprefix("Value error, ").rstrip(".")


def check_email(value: str) -> str:
    """The app's own rule for an account's email address (backend/schemas/common.py)."""
    from pydantic import TypeAdapter, ValidationError

    from backend.schemas.common import LowerEmail

    try:
        return TypeAdapter(LowerEmail).validate_python(value)
    except ValidationError as exc:
        raise ValueError(_pydantic_message(exc)) from None


def check_name(value: str) -> str:
    from pydantic import TypeAdapter, ValidationError

    from backend.schemas.common import Name

    if not value.strip():
        raise ValueError("Please enter a name")
    try:
        return TypeAdapter(Name).validate_python(value)
    except ValidationError:
        raise ValueError("That name is too long: 200 characters at most") from None


def check_password(value: str) -> str:
    """The app's own password rules. Needs the settings (keevah.env), as anything in backend.services does."""
    from backend.services.auth_service import validate_password_strength

    if len(value) > 256:
        raise ValueError("Password must be at most 256 characters")
    return validate_password_strength(value)


def missing_from_environment(environ: Mapping[str, str]) -> list[str]:
    missing = [] if "GEMINI_API_KEY" in environ else ["GEMINI_API_KEY"]
    return missing + [name for name in NO_INPUT_VARIABLES[1:] if not environ.get(name, "").strip()]


def _missing_message(missing: list[str]) -> str:
    return ("Keevah can't set itself up without asking (--no-input): set " + ", ".join(missing)
            + " in the environment. GEMINI_API_KEY may be empty; the others may not.")


def answers_from_environment(environ: Mapping[str, str]) -> Answers:
    """A first run with --no-input (CI, scripts). Needs the settings, for the password rules."""
    if missing := missing_from_environment(environ):
        raise SetupError(_missing_message(missing))
    checked = {}
    for name, check in (("GEMINI_API_KEY", check_gemini_key), ("KEEVAH_ADMIN_EMAIL", check_email),
                        ("KEEVAH_ADMIN_NAME", check_name), ("KEEVAH_ADMIN_PASSWORD", check_password)):
        try:
            checked[name] = check(environ[name])
        except ValueError as exc:
            raise SetupError(f"{name}: {str(exc).rstrip('.')}.") from None
    return Answers(*checked.values())


# ------------------------------------------------------------------ asking in the console


def _ask(prompt: str, check, *, hidden: bool = False) -> str:
    while True:
        try:
            value = getpass.getpass(prompt) if hidden else input(prompt)
        except EOFError:
            raise SetupError("Setup needs answers, and there was no one to give them. Run keevah in a terminal, "
                             "or use --no-input.") from None
        try:
            return check(value)
        except ValueError as exc:
            print(f"  {str(exc).rstrip('.')}. Please try again.")


def ask_gemini_key(*, again: bool = False) -> str | None:
    print("Keevah answers calls with Google Gemini. Paste your Gemini API key (https://aistudio.google.com/apikey).")
    if again:
        print("Press Enter to keep the key you have. Typing is hidden.")
    else:
        print("Press Enter to add it later. Typing is hidden.")
    key = _ask("Gemini API key: ", check_gemini_key, hidden=True)
    if key:
        print(f"  Got it: a key ending in ...{key[-4:]}")
    elif not again:
        print(f"  {NO_GEMINI_KEY}")
    return key or None


def ask_admin_details() -> tuple[str, str]:
    print("\nNow the first super admin: the account that runs Keevah and adds organisations.")
    email = _ask("Email address: ", check_email)
    name = _ask("Full name: ", check_name)
    return email, name


def ask_password() -> str:
    from backend.services.auth_service import MIN_PASSWORD_LENGTH

    print(f"Choose a password: at least {MIN_PASSWORD_LENGTH} characters, with an uppercase and a lowercase letter, "
          "a digit and a symbol. Typing is hidden.")
    while True:
        password = _ask("Password: ", check_password, hidden=True)
        if _ask("Type it again: ", str, hidden=True) == password:
            return password
        print("  The two don't match. Please try again.")


# ------------------------------------------------------------------ the first run


def create_super_admin(answers: Answers) -> None:
    """The same steps as scripts/seed_db.py: the tables, then the account. The password is only ever hashed."""
    from backend import models  # noqa: F401  (registers the tables)
    from backend.database import Base, SessionLocal, engine, run_migrations
    from backend.services.bootstrap import seed_super_admin

    Base.metadata.create_all(engine)
    run_migrations(engine)
    with SessionLocal() as db:
        seed_super_admin(db, answers.email, answers.password, answers.name)
    engine.dispose()


def _undo_first_run(data_dir: Path) -> None:
    """A first run that didn't finish leaves nothing behind, so the next one starts afresh."""
    database = sys.modules.get("backend.database")
    if database is not None:
        database.engine.dispose()  # Windows can't delete an open file
    for name in (ENV_FILE, DATABASE_FILE, f"{DATABASE_FILE}-wal", f"{DATABASE_FILE}-shm"):
        (data_dir / name).unlink(missing_ok=True)


def first_run(data_dir: Path, *, interactive: bool) -> None:
    if problem := orphan_database_problem(data_dir):
        raise SetupError(problem)
    print(f"\nFirst run: setting Keevah up in {data_dir}\n")
    shell = dict(os.environ)  # the answers for --no-input: use_data_dir takes GEMINI_API_KEY out of os.environ
    if interactive:
        gemini_api_key = ask_gemini_key() or ""
        email, name = ask_admin_details()
    else:
        if missing := missing_from_environment(shell):
            raise SetupError(_missing_message(missing))
        gemini_api_key = shell["GEMINI_API_KEY"].strip()

    write_env_file(data_dir / ENV_FILE, first_run_settings(data_dir, gemini_api_key))
    try:
        use_data_dir(data_dir)
        if interactive:
            answers = Answers(gemini_api_key, email, name, ask_password())
        else:
            answers = answers_from_environment(shell)
            if not answers.gemini_api_key:
                print(NO_GEMINI_KEY)
        create_super_admin(answers)
    except BaseException:
        _undo_first_run(data_dir)
        raise
    print(f"\nKeevah is set up. Sign in to the dashboard as {answers.email}.")
    print(f"Your settings and keys are in {data_dir / ENV_FILE}. Keep that file private, and back it up with "
          f"{DATABASE_FILE}.\n")


def setup(data_dir: Path, *, interactive: bool) -> int:
    """keevah setup: the first run without starting Keevah, or a new Gemini API key once it is set up."""
    make_data_dir(data_dir)
    env_path = data_dir / ENV_FILE
    if not env_path.exists():
        first_run(data_dir, interactive=interactive)
        print("Start Keevah with: keevah")
        return 0
    if interactive:
        key = ask_gemini_key(again=True)
        if key is None:
            print("Nothing changed.")
            return 0
    else:
        if "GEMINI_API_KEY" not in os.environ:
            raise SetupError("keevah setup --no-input changes the Gemini API key: set GEMINI_API_KEY first.")
        try:
            key = check_gemini_key(os.environ["GEMINI_API_KEY"])
        except ValueError as exc:
            raise SetupError(f"GEMINI_API_KEY: {exc}") from None
    set_env_value(env_path, "GEMINI_API_KEY", key)
    print(f"Saved in {env_path}. If Keevah is running, stop it with Ctrl+C and start it again to use the new key.")
    return 0


# ------------------------------------------------------------------ running the services


def _port_taken(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if os.name != "nt":
            # As uvicorn binds: connections that closed a moment ago don't hold the port.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        # A program listening on every address can still let a bind to 127.0.0.1 through (macOS): ask it directly.
        return probe.connect_ex((host, port)) == 0


def port_problem(host: str, port: int) -> str | None:
    if not _port_taken(host, port):
        return None
    other = port + 1 if port < 65535 else port - 1
    return (f"Port {port} is already in use on this computer, so Keevah can't start there.\n"
            f"Close the program that is using it, or start Keevah on another port with --port, "
            f"for example: keevah --port {other}")


def child_command(args: list[str]) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, str(Path(__file__).resolve()), *args]


def service_environment(data_dir: Path, port: int, *, telephony: bool) -> dict[str, str]:
    env_file = data_dir / ENV_FILE
    # keevah.env decides: a setting the shell also has (a GEMINI_API_KEY for other tools) would otherwise win.
    shadowing = _keys_in(env_file)  # upper case, as is each name it is compared with: settings are read in any case
    env = {key: value for key, value in os.environ.items() if key.upper() not in shadowing}
    env["KEEVAH_ENV_FILE"] = str(env_file)
    # This run's choice, set after the filter above so it wins over keevah.env and the shell alike: the backend must
    # know whether telephony is off on purpose (then the System page says so instead of reporting an outage).
    env["TELEPHONY_ENABLED"] = "true" if telephony else "false"
    env["BACKEND_URL"] = f"http://{HOST}:{port}"  # where the telephony service reaches the backend this run
    env["KEEVAH_LAUNCHER"] = "1"  # the dashboard can restore a backup: this launcher does the swap
    # Waiting audio came after the first keevah.env files were written: one that doesn't name its folder keeps it in
    # the data folder too, never inside the app.
    if "WAITING_AUDIO_DIR" not in shadowing:
        env["WAITING_AUDIO_DIR"] = (data_dir / "waiting-audio").as_posix()
    if "RECORDINGS_DIR" not in shadowing:  # call recordings (#32), likewise
        env["RECORDINGS_DIR"] = (data_dir / "recordings").as_posix()
    for name in NO_INPUT_VARIABLES[1:]:
        env.pop(name, None)  # the first run's answers, the password among them, stay in this process
    return env


@dataclass
class Service:
    name: str
    process: subprocess.Popen

    def running(self) -> bool:
        return self.process.poll() is None


def start_service(name: str, args: list[str], data_dir: Path, env: dict[str, str]) -> Service:
    # Their own process group: Ctrl+C reaches only the launcher, which stops each service once, in order.
    if os.name == "nt":
        options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        options = {"start_new_session": True}
    return Service(name, subprocess.Popen(child_command(args), cwd=data_dir, env=env, **options))


def stop_services(services: list[Service]) -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # a second Ctrl+C mustn't cut the stop short
    for service in services:
        if service.running():
            try:
                service.process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
            except OSError:
                pass
    deadline = time.monotonic() + STOP_TIMEOUT
    for service in services:
        try:
            service.process.wait(max(0.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            print(f"The {service.name} didn't stop within {STOP_TIMEOUT} seconds; ending it.", file=sys.stderr)
            service.process.kill()
            service.process.wait()


def _stop_on_signals() -> None:
    """`kill`, closing the terminal, or Ctrl+Break on Windows stop Keevah the way Ctrl+C does."""
    def interrupt(_signum, _frame):
        raise KeyboardInterrupt

    # Started in the background by a script, Keevah inherits SIGINT ignored; `kill -INT` must still stop it.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    for name in ("SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), interrupt)
    if hasattr(signal, "SIGHUP") and signal.getsignal(signal.SIGHUP) is not signal.SIG_IGN:  # nohup: keep running
        signal.signal(signal.SIGHUP, interrupt)


def _no_proxy_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 127.0.0.1 never goes through a proxy


def wait_until_answering(url: str, services: list[Service]) -> bool:
    """True once the dashboard answers; False if a service stopped first."""
    opener, started, noted = _no_proxy_opener(), time.monotonic(), False
    while all(service.running() for service in services):
        try:
            with opener.open(url + "/", timeout=2):
                return True
        except urllib.error.HTTPError:
            return True  # it answered, with an error page the browser will show
        except OSError:
            pass
        if not noted and time.monotonic() - started > 30:
            print("Still starting...")
            noted = True
        time.sleep(0.5)
    return False


def open_in_browser(url: str) -> None:
    if platform.system() == "Linux":
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            print(f"Open {url} in a browser.")  # a server without a desktop: no browser to open
            return
        if getattr(sys, "frozen", False):
            # The packaged app's libraries mustn't reach the browser (PyInstaller saves the original path).
            original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
            if original is None:
                os.environ.pop("LD_LIBRARY_PATH", None)
            else:
                os.environ["LD_LIBRARY_PATH"] = original
    if USER_UMASK is not None:
        # The browser may start as Keevah's child (xdg-open on Linux): the person's downloads keep their own umask.
        # The services are already running with Keevah's, and this process writes nothing more.
        os.umask(USER_UMASK)
    threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()


# ------------------------------------------------------------------ restores asked for in the dashboard

RESTORE_DIR = "restore"
RESTORE_REQUEST = "request.json"
RESTORE_STATUS = "status.json"


def read_restore_request(data_dir: Path) -> dict | None:
    """The restore the dashboard asked for, removed as it's read (never through a link). None when there's none, or
    it isn't one the dashboard wrote."""
    import json
    import re

    path = data_dir / RESTORE_DIR / RESTORE_REQUEST
    if not (path.exists() or path.is_symlink()):
        return None
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            data = os.read(fd, 4097)
        finally:
            os.close(fd)
    except OSError:
        data = b""
    path.unlink(missing_ok=True)
    try:
        request = json.loads(data) if len(data) <= 4096 else None
    except ValueError:
        request = None
    if not isinstance(request, dict) or not re.fullmatch(r"[0-9a-f]{16}", str(request.get("id", ""))):
        return None
    by = request.get("requested_by")
    return {"id": request["id"], "requested_by": by if isinstance(by, int) and not isinstance(by, bool) else None}


def restore_from_request(data_dir: Path, request: dict, *, stop, start, answering) -> str:
    """Swap in the backup the dashboard checked (always <data folder>/restore/staged, never a path from the
    request), around stopping and starting Keevah. Returns the outcome: succeeded, failed or rolled_back."""
    from scripts import restore_backup

    work = data_dir / RESTORE_DIR
    status, journal = work / RESTORE_STATUS, work / "journal.json"
    stop()
    code = restore_backup.main(["--staged", str(work / "staged"), "--apply", "--root", str(data_dir),
                                "--journal", str(journal), "--status", str(status), "--id", request["id"],
                                *(["--by", str(request["requested_by"])] if request["requested_by"] else [])])
    start()
    if code != 0:
        _finish_restore(status, "failed", None)
        return "failed"
    if answering():
        journal.unlink(missing_ok=True)
        _finish_restore(status, "succeeded", None)
        return "succeeded"
    stop()
    try:
        restore_backup.rollback(journal)
        outcome, note = "rolled_back", "Keevah didn't start on the restored backup, so the files it replaced were put back."
    except (OSError, ValueError) as exc:
        outcome, note = "failed", f"Keevah didn't start on the restored backup, and putting the old files back failed ({exc})."
    start()
    _finish_restore(status, outcome, note)
    return outcome


def restore_command(argv: list[str]) -> int:
    """`keevah restore FILE [--apply] [--decrypted] [--data-dir FOLDER]`: scripts/restore_backup.py on this data
    folder (Keevah must be stopped for --apply)."""
    parser = argparse.ArgumentParser(prog="keevah restore", add_help=False)
    parser.add_argument("--data-dir")
    known, rest = parser.parse_known_args(argv)
    from scripts import restore_backup

    return restore_backup.main([*rest, "--root", str(resolve_data_dir(known.data_dir))])


def _finish_restore(status: Path, outcome: str, note: str | None) -> None:
    import json

    try:
        value = json.loads(status.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        value = {}
    detail = " ".join(x for x in (value.get("detail"), note) if x) or None
    temp = status.with_name(status.name + ".tmp")
    temp.write_text(json.dumps({**value, "step": "done", "outcome": outcome, "detail": detail}), encoding="utf-8")
    os.replace(temp, status)


def run_services(data_dir: Path, port: int, *, telephony: bool, browser: bool) -> int:
    url = f"http://{HOST}:{port}"
    env = service_environment(data_dir, port, telephony=telephony)
    _stop_on_signals()
    services: list[Service] = []

    def start_all() -> None:
        services.clear()
        services.append(start_service("backend", ["_backend", "--port", str(port)], data_dir, env))
        if telephony:
            services.append(start_service("telephony service", ["_telephony"], data_dir, env))

    def restore_if_asked() -> bool:
        request = read_restore_request(data_dir)
        if request is None:
            return False
        print("\nRestoring a backup asked for in the dashboard. Keevah will restart.")
        outcome = restore_from_request(data_dir, request, stop=lambda: stop_services(list(services)),
                                       start=start_all, answering=lambda: wait_until_answering(url, services))
        print({"succeeded": "Restored. Keevah is running on the restored data.",
               "rolled_back": "Keevah didn't start on the restored data, so the old files were put back.",
               "failed": "The restore didn't go ahead; see the dashboard."}[outcome] + "\n")
        signal.signal(signal.SIGINT, signal.default_int_handler)  # stop_services ignores Ctrl+C while it stops
        return True

    try:
        if not restore_if_asked():  # one asked for just before Keevah stopped goes first
            start_all()
        if not wait_until_answering(url, services):
            return _one_stopped(services, before_ready=True)
        print(f"\nKeevah is running. Your data is in {data_dir}")
        print(f"Dashboard: {url}")
        if telephony:
            print("Telephony: on, for calls from Asterisk on this computer")
        print("Press Ctrl+C to stop.\n")
        if browser:
            open_in_browser(url)
        ticks = 0
        while all(service.running() for service in services):
            time.sleep(0.5)
            ticks += 1
            if ticks % 2 == 0:
                restore_if_asked()
        return _one_stopped(services, before_ready=False)
    except KeyboardInterrupt:
        print("\nStopping Keevah...")
        stop_services(services)
        print("Keevah has stopped.")
        return 0


def _one_stopped(services: list[Service], *, before_ready: bool) -> int:
    stopped = next(service for service in services if not service.running())
    others = [service for service in services if service.running()]
    when = "before the dashboard answered" if before_ready else "unexpectedly"
    print(f"\nThe {stopped.name} stopped {when} (exit code {stopped.process.returncode}). The lines above say why.",
          file=sys.stderr)
    if others:
        print("Stopping the " + " and the ".join(service.name for service in others) + " too.", file=sys.stderr)
    stop_services(others)
    return 1


def start(args: argparse.Namespace, data_dir: Path) -> int:
    print(f"Keevah {app_version()} (Preview)")
    if problem := port_problem(HOST, args.port):
        print(problem, file=sys.stderr)
        return 1
    make_data_dir(data_dir)
    if not (data_dir / ENV_FILE).exists():
        first_run(data_dir, interactive=not args.no_input)
    use_data_dir(data_dir)
    telephony = platform.system() == "Linux" if args.telephony is None else args.telephony
    return run_services(data_dir, args.port, telephony=telephony, browser=not args.no_browser)


# ------------------------------------------------------------------ the internal commands (child processes)


def _stop_with_the_launcher() -> None:
    """A service stops itself, as on Ctrl+C, if the launcher goes away without stopping it (killed, say): the
    services run in process groups of their own, so nothing else would reach them."""
    parent = os.getppid()

    def watch() -> None:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            handle = kernel32.OpenProcess(0x00100000, False, parent)  # SYNCHRONIZE: enough to wait for its end
            if not handle:
                return
            kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)  # INFINITE
        else:
            while os.getppid() == parent:  # an orphan is handed to another parent
                time.sleep(1)
        signal.raise_signal(signal.SIGINT)  # both services stop on SIGINT as on Ctrl+C

    threading.Thread(target=watch, name="launcher-watch", daemon=True).start()


def serve_backend(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="keevah _backend")
    parser.add_argument("--port", type=int, required=True)
    port = parser.parse_args(argv).port
    _stop_with_the_launcher()
    import uvicorn

    from backend.main import app

    # One worker: the live-call registry that feeds the dashboard lives in process memory. The proxy settings are
    # scripts/run.sh's, so /internal/* recognises requests that came through a reverse proxy.
    uvicorn.run(app, host=HOST, port=port, workers=1, proxy_headers=True, forwarded_allow_ips="127.0.0.1")
    return 0


def serve_telephony(argv: list[str]) -> int:
    import asyncio
    from contextlib import suppress

    from telephony import server

    if os.name == "nt":  # the launcher stops it with Ctrl+Break; finish calls as on Ctrl+C
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    _stop_with_the_launcher()
    with suppress(KeyboardInterrupt):
        asyncio.run(server.main())
    return 0


def check_font(argv: list[str]) -> int:
    """`keevah _fontcheck <slot>`: one uploaded font checked in a child of the backend (backend/services/font_check.py,
    the upload on standard input). The package has no Python to run it with, so it runs as this program."""
    from backend.services import font_check

    return font_check.main(["font_check", *argv])


def check_fonts() -> None:
    """For the self-check: a small variable font, made here, goes through the upload check as the backend runs it
    (in the package, `keevah _fontcheck`), so fontTools' table modules and brotli must be in the bundle."""
    from io import BytesIO

    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    from backend.services import brand_fonts

    def box():
        pen = TTGlyphPen(None)
        pen.moveTo((50, 0))
        pen.lineTo((50, 700))
        pen.lineTo((450, 700))
        pen.lineTo((450, 0))
        pen.closePath()
        return pen.glyph()

    builder = FontBuilder(unitsPerEm=1000, isTTF=True)
    builder.setupGlyphOrder([".notdef", "A"])
    builder.setupCharacterMap({0x41: "A"})
    builder.setupGlyf({".notdef": box(), "A": box()})
    builder.setupHorizontalMetrics({".notdef": (500, 50), "A": (500, 50)})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "Self Check", "styleName": "Regular"})
    builder.setupOS2()
    builder.setupPost()
    builder.setupFvar(axes=[("wght", 100, 400, 900, "Weight")], instances=[])
    builder.setupStat([{"tag": "wght", "name": "Weight", "values": [{"value": 400, "name": "Regular", "flags": 2}]}])
    builder.font.flavor = "woff2"
    upload = BytesIO()
    builder.font.save(upload)
    woff2, low, high = brand_fonts.reencode(upload.getvalue(), "variable")
    assert woff2[:4] == b"wOF2" and (low, high) == (100, 900), "uploaded fonts"


def check_guide() -> None:
    """For the self-check: About Keevah's manuals and feature list (#62) are in the bundle, where the help chat reads
    them (packaging/keevah.spec puts them under docs/ and backend/guide/)."""
    import json

    from backend.services import guide_corpus

    sections = guide_corpus.load()
    assert len(sections) >= 10, f"the guide has {len(sections)} sections"
    assert {s.manual for s in sections} == {"admin", "using"}, "the guide's manuals aren't both in the bundle"
    features = guide_corpus.base_dir() / guide_corpus.FEATURES
    assert features.is_file(), "the guide's feature list isn't in the bundle"
    listed = json.loads(features.read_text(encoding="utf-8"))
    assert listed["steps"] and listed["features"], "the guide's feature list is empty"


def self_check(argv: list[str]) -> int:
    """For the package build: what the app only loads when it needs it is in the bundle (KEEVAH_ENV_FILE set)."""
    import audioop  # noqa: F401  (call audio)
    import zoneinfo

    import docx  # noqa: F401  (knowledge base uploads)
    import numpy  # noqa: F401
    import pypdf  # noqa: F401
    import boto3  # noqa: F401  (backups to S3-compatible storage)
    import pyrage  # noqa: F401  (backups)
    import smbclient  # noqa: F401  (backups to an SMB share)
    from google import genai

    import backend.main  # noqa: F401
    import telephony.server  # noqa: F401
    from backend.services import system_status
    from backend.services.auth_service import hash_password, verify_password

    assert verify_password("Self-check 1!", hash_password("Self-check 1!")), "password hashing"
    zoneinfo.ZoneInfo("Asia/Dubai")  # opening hours; Windows has no time-zone files of its own
    genai.Client(api_key="self-check")
    assert (bundle_dir() / "frontend" / "dist" / "index.html").is_file(), "the dashboard isn't in the bundle"

    import asyncio
    import tempfile

    from backend.database import SessionLocal
    from backend.services.scheduler import Scheduler

    async def one_scheduler(lock: Path) -> None:  # the timed jobs run in one process only, on every system
        first, second = Scheduler(SessionLocal, lock_path=lock), Scheduler(SessionLocal, lock_path=lock)
        assert await first.start(), "the scheduler couldn't take its lock"
        try:
            assert not await second.start(), "a second scheduler took the lock as well"
        finally:
            await first.stop()

    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(one_scheduler(Path(folder) / "scheduler.lock"))

    # Report downloads: reportlab, its embedded fonts, arabic_reshaper and openpyxl.
    from datetime import datetime

    from backend.schemas.reports import Card, Column, ReportResult, Table
    from backend.services.reports import exporters

    report = ReportResult(
        key="self_check", title="Self-check", subtitle="", organisation="Keevah", generated_by="Keevah",
        generated_at=datetime(2026, 1, 1), time_zone="UTC", period_label="1 Jan 2026", chips=[],
        cards=[Card(key="calls", label="Calls", value=1, display="1", note="↑ 1 call")],
        tables=[Table(key="calls", title="Calls", columns=[Column(key="name", label="Caller name", kind="text")],
                      rows=[{"name": "أحمد"}], total_rows=1, page=1, page_size=1)])
    assert exporters.to_pdf(report)[:4] == b"%PDF", "report PDFs"
    assert exporters.to_xlsx(report)[:2] == b"PK", "report Excel files"
    check_fonts()  # uploaded fonts: fontTools and brotli, through `keevah _fontcheck`
    check_guide()  # About Keevah: the manuals and the feature list
    version = system_status.app_version()
    assert version == app_version(), f"the app reports version {version}"
    print(f"Self-check passed: Keevah {version}")
    return 0


INTERNAL = {"_backend": serve_backend, "_telephony": serve_telephony, "_selfcheck": self_check,
            "_fontcheck": check_font}


# ------------------------------------------------------------------ the command line


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="keevah",
        description="Start Keevah, the AI phone receptionist, and open its dashboard. The first run sets it up.")
    parser.add_argument("command", nargs="?", choices=("start", "setup"), default="start",
                        help="start (the default), or setup: set Keevah up, or change the Gemini API key")
    parser.add_argument("--version", action="version", version=f"Keevah {app_version()}")
    parser.add_argument("--data-dir", metavar="FOLDER",
                        help="where Keevah keeps its settings and data (default: "
                             f"{default_data_dir(platform.system(), os.environ, Path.home())})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help=f"the dashboard's port on 127.0.0.1 (default: {DEFAULT_PORT})")
    parser.add_argument("--no-browser", action="store_true", help="don't open the dashboard in a browser")
    parser.add_argument("--telephony", action=argparse.BooleanOptionalAction, default=None,
                        help="start the telephony service for calls from Asterisk (default: on Linux only)")
    parser.add_argument("--no-input", action="store_true",
                        help="never ask: a first run reads GEMINI_API_KEY, KEEVAH_ADMIN_EMAIL, KEEVAH_ADMIN_NAME "
                             "and KEEVAH_ADMIN_PASSWORD from the environment")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in INTERNAL:
        return INTERNAL[argv[0]](argv[1:])
    if argv and argv[0] == "restore":
        return restore_command(argv[1:])
    parser = build_parser()
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    data_dir = resolve_data_dir(args.data_dir)
    try:
        if args.command == "setup":
            return setup(data_dir, interactive=not args.no_input)
        return start(args, data_dir)
    except SetupError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped before Keevah was set up. Nothing was saved; the next run starts the setup again.")
        return 130


def _own_console_window() -> bool:
    """Windows: true when Keevah opened its console (started from Explorer); the window closes when it exits."""
    try:
        import ctypes

        return ctypes.windll.kernel32.GetConsoleProcessList((ctypes.c_uint * 2)(), 2) <= 1
    except (AttributeError, OSError):
        return False


if __name__ == "__main__":
    multiprocessing.freeze_support()
    keep_files_private()
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, str(bundle_dir()))  # run from source: backend and telephony are in the project folder
    for stream in (sys.stdout, sys.stderr):
        # Line by line, also into a pipe or a log file; a folder name the console can't show mustn't stop Keevah.
        stream.reconfigure(line_buffering=True, errors="backslashreplace")
    code = main()
    if code not in (0, 130) and os.name == "nt" and sys.stdin.isatty() and _own_console_window():
        input("\nPress Enter to close this window.")
    sys.exit(code)
