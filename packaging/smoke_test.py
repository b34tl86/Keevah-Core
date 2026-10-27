"""Smoke-tests a built package, as the release workflow does on each system before zipping it.

    python packaging/smoke_test.py dist/keevah/keevah [--port 8003] [--telephony]

Runs the packaged app as a person would, without questions: a temporary data folder (with a space in its name, like
macOS's "Application Support"), no browser, and a first run that reads a test admin from the environment with an
empty Gemini key. Then it checks that:
- `keevah --version` and the System page report the version in pyproject.toml;
- the dashboard answers, and the test admin can sign in through the API, with no cookie marked Secure (a package
  serves plain http on 127.0.0.1);
- with --telephony the telephony service answers its health check; without it (as on macOS and Windows) the System
  page reports telephony and the transfer announcements folder as not set up, not as faults;
- a second copy on the same port refuses with the plain port message;
- keevah.env, the data folder and everything in it are owner-only (macOS, Linux), and the admin's password is in no
  file;
- nothing was written into the bundle;
- SIGINT (Ctrl+Break on Windows) stops the launcher and every service it started;
- a launcher that is killed outright takes its services with it;
- the bundle holds what the app loads only when it needs it (`keevah _selfcheck`).

The telephony listeners always get free ports of their own, so a run never touches a telephony service already on
this computer. The data folder is deleted afterwards. Standard library only.
"""
import argparse
import http.cookies
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
READY_LINE = "Press Ctrl+C to stop."
START_TIMEOUT = 240  # a first start on a cold Windows runner, with the virus scanner reading every file, is slow
STOP_TIMEOUT = 45
WINDOWS = os.name == "nt"


class SmokeFailure(Exception):
    pass


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)
    print(f"  ok: {message}")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def port_answers(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def readable(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except PermissionError:  # Windows: a file another process holds a lock on (the scheduler's lock file)
        return b""


def files_in(folder: Path) -> set[str]:
    return {str(path.relative_to(folder)) for path in folder.rglob("*")}


def open_to_others(folder: Path) -> list[str]:
    """What in the folder its owner's group or others may read, write or enter (POSIX)."""
    found = []
    for path in folder.rglob("*"):
        try:
            if path.stat().st_mode & 0o077:
                found.append(str(path.relative_to(folder)))
        except FileNotFoundError:  # Keevah is running: SQLite's -wal and -shm come and go
            pass
    return sorted(found)


class Http:
    """Just enough of a browser: cookies kept by hand, every Set-Cookie recorded, and never through a proxy. A
    package's first run writes COOKIE_SECURE=false into keevah.env, since it serves plain http on 127.0.0.1, where
    Safari may drop a Secure cookie; so no cookie may be marked Secure."""

    def __init__(self, port: int):
        self.base = f"http://127.0.0.1:{port}"
        self.cookies: dict[str, str] = {}
        self.set_cookies: list[http.cookies.Morsel] = []
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, bytes]:
        headers = {}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if "csrf_token" in self.cookies:
            headers["X-CSRF-Token"] = self.cookies["csrf_token"]
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=30) as response:
                status, content, set_cookies = response.status, response.read(), response.headers.get_all("Set-Cookie")
        except urllib.error.HTTPError as error:
            status, content, set_cookies = error.code, error.read(), error.headers.get_all("Set-Cookie")
        for header in set_cookies or []:
            jar = http.cookies.SimpleCookie()
            jar.load(header)
            for name, morsel in jar.items():
                self.cookies[name] = morsel.value
                self.set_cookies.append(morsel)
        return status, content


def keevah_processes(executable: Path) -> list[str]:
    """Running processes started from this package (the launcher and its services share one executable)."""
    if WINDOWS:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {executable.name}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True).stdout
        return [line for line in out.splitlines() if executable.name.lower() in line.lower()]
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    found = []
    for line in out.splitlines():
        pid, _, command = line.strip().partition(" ")
        if int(pid) != os.getpid() and (command == str(executable) or command.startswith(f"{executable} ")):
            found.append(line.strip())
    return found


class Launch:
    """keevah running in the background, its console collected line by line."""

    def __init__(self, command: list, env: dict[str, str]):
        group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}
        self.output: list[str] = []
        self.ready = threading.Event()
        self.process = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, encoding="utf-8", errors="replace", **group)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self) -> None:
        for line in self.process.stdout:
            self.output.append(line.rstrip("\n"))
            print(f"  | {line.rstrip()}", flush=True)
            if READY_LINE in line:
                self.ready.set()

    def wait_until_ready(self) -> None:
        deadline = time.monotonic() + START_TIMEOUT
        while not self.ready.is_set():
            if self.process.poll() is not None:
                raise SmokeFailure(f"keevah exited with code {self.process.returncode} before it was ready")
            if time.monotonic() > deadline:
                raise SmokeFailure(f"keevah wasn't ready within {START_TIMEOUT} s")
            time.sleep(0.5)

    def interrupt(self) -> None:
        self.process.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGINT)

    def said(self, text: str) -> bool:
        return any(text in line for line in self.output)


def wait_until_gone(executable: Path, port: int, seconds: float) -> list[str]:
    deadline = time.monotonic() + seconds
    while (left := keevah_processes(executable)) or port_answers(port):
        if time.monotonic() > deadline:
            return left or [f"something still answers on port {port}"]
        time.sleep(0.5)
    return []


def end_leftovers(executable: Path) -> None:
    """After a failure, nothing from this package may stay running (it would hold the port for the next run)."""
    time.sleep(2)  # the services notice a lost launcher within a second or so
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/IM", executable.name], capture_output=True)
        return
    for line in keevah_processes(executable):
        pid = int(line.split()[0])
        print(f"  ending a leftover process: {line.strip()}", file=sys.stderr)
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("executable", type=Path)
    parser.add_argument("--port", type=int, help="the dashboard's port (default: a free one)")
    parser.add_argument("--telephony", action="store_true", help="also start the telephony service and check it")
    args = parser.parse_args()

    executable = args.executable.resolve()
    bundle = executable.parent
    expected = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    port = args.port or free_port()
    scratch = Path(tempfile.mkdtemp(prefix="keevah-smoke-")).resolve()  # as keevah shows it (no 8.3 or /var link)
    data = scratch / "Keevah Data"
    password = "Smoke-" + secrets.token_urlsafe(12) + "!9a"
    env = {k: v for k, v in os.environ.items() if k != "KEEVAH_ENV_FILE"}
    env.update({
        "GEMINI_API_KEY": "", "KEEVAH_ADMIN_EMAIL": "smoke.admin@example.com", "KEEVAH_ADMIN_NAME": "Smoke Test",
        "KEEVAH_ADMIN_PASSWORD": password, "FASTAGI_PORT": str(free_port()), "AUDIOSOCKET_PORT": str(free_port()),
    })
    before = files_in(bundle)
    run = None
    print(f"Smoke test: {executable} (expecting {expected}) on port {port}, data in {data}")
    try:
        if port_answers(port):
            raise SmokeFailure(f"port {port} is already in use; choose another with --port")
        shown = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=120)
        check(shown.returncode == 0 and expected in shown.stdout, f"keevah --version says {shown.stdout.strip()!r}")

        command = [executable, "--data-dir", data, "--port", str(port), "--no-browser", "--no-input",
                   "--telephony" if args.telephony else "--no-telephony"]
        run = Launch(command, env)
        run.wait_until_ready()
        check(run.said("First run: setting Keevah up"), "the first run sets Keevah up without questions")
        check(run.said(str(data)), "the data folder is named in the console")
        check(run.said(f"Dashboard: http://127.0.0.1:{port}"), "the dashboard address is in the console")

        client = Http(port)
        status, page = client.request("GET", "/")
        check(status == 200 and b'id="root"' in page, f"the dashboard answers (HTTP {status})")
        status, body = client.request("POST", "/auth/login", {"email": env["KEEVAH_ADMIN_EMAIL"], "password": password})
        check(status == 200 and json.loads(body).get("status") == "signed_in", f"the test admin signs in (HTTP {status})")
        secure = sorted(morsel.key for morsel in client.set_cookies if morsel["secure"])
        check(bool(client.set_cookies) and not secure,
              "signing in sets cookies, none marked Secure" + (f": {secure}" if secure else ""))
        status, body = client.request("GET", "/api/system/status")
        system = json.loads(body) if status == 200 else {}
        check(system.get("version") == expected, f"the System page reports version {system.get('version')}")
        check(system.get("environment") == "production", "it runs as production")
        if args.telephony:
            telephony = None
            for _ in range(30):
                status, body = client.request("GET", "/api/system/status")
                telephony = next(c for c in json.loads(body)["checks"] if c["name"] == "telephony")
                if telephony["status"] == "ok":
                    break
                time.sleep(1)
            check(telephony["status"] == "ok", f"the telephony service answers its health check ({telephony['detail']})")
        else:  # macOS and Windows: telephony is off on purpose, a known state rather than an outage
            checks = {c["name"]: c for c in system.get("checks", [])}
            for name in ("telephony", "whisper_dir"):
                found = checks.get(name, {})
                check(found.get("status") == "not_configured",
                      f"{name} is reported as not set up, not as a fault ({found.get('status')}: {found.get('detail')})")

        second = subprocess.run([executable, "--data-dir", data, "--port", str(port), "--no-browser", "--no-input"],
                                env=env, capture_output=True, text=True, timeout=120)
        check(second.returncode != 0 and str(port) in second.stderr and "--port" in second.stderr,
              "a second copy on the same port refuses, naming the port and --port")

        env_file = data / "keevah.env"
        check(env_file.is_file(), "keevah.env is in the data folder")
        if not WINDOWS:
            check(env_file.stat().st_mode & 0o777 == 0o600, "keevah.env is owner-only (600)")
            check(data.stat().st_mode & 0o777 == 0o700, "the data folder is owner-only (700)")
            # umask 077: the database, its -wal and -shm, the lock and the logs, not just the files Keevah sets itself
            shared = open_to_others(data)
            check(not shared, "everything in the data folder is owner-only" + (f": {shared}" if shared else ""))
        holding = [p.name for p in data.rglob("*") if p.is_file() and password.encode() in readable(p)]
        check(not holding, f"the admin's password is in no file in the data folder {holding or ''}".strip())

        run.interrupt()
        try:
            code = run.process.wait(STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise SmokeFailure(f"keevah didn't stop within {STOP_TIMEOUT} s of the interrupt") from None
        run.reader.join(10)
        check(code == 0, f"keevah stopped cleanly (exit code {code})")
        check(run.said("Keevah has stopped."), "it says it has stopped")
        left = wait_until_gone(executable, port, 5)
        check(not left, "no Keevah process is left running, and the port is free" + (f": {left}" if left else ""))

        print("  Again, then the launcher is killed outright:")
        run = Launch(command, env)
        run.wait_until_ready()
        check(not run.said("First run"), "the second start doesn't set Keevah up again")
        run.process.kill()
        run.process.wait()
        left = wait_until_gone(executable, port, 20)
        check(not left, "its services stop by themselves" + (f": {left}" if left else ""))

        selfcheck = subprocess.run([executable, "_selfcheck"], env={**env, "KEEVAH_ENV_FILE": str(env_file)},
                                   cwd=data, capture_output=True, text=True, timeout=180)
        print("\n".join(f"  | {line}" for line in (selfcheck.stdout + selfcheck.stderr).splitlines()))
        check(selfcheck.returncode == 0, "the self-check passes")

        written = sorted(files_in(bundle) - before)
        check(not written, "nothing was written into the bundle" + (f": {written[:10]}" if written else ""))
    except SmokeFailure as failure:
        print(f"\nSMOKE TEST FAILED: {failure}", file=sys.stderr)
        return 1
    finally:
        if run is not None and run.process.poll() is None:  # failed while running: stop it as a person would
            run.interrupt()
            try:
                run.process.wait(STOP_TIMEOUT)
            except subprocess.TimeoutExpired:
                run.process.kill()
                run.process.wait()
        end_leftovers(executable)
        shutil.rmtree(scratch, ignore_errors=True)
    print("\nSmoke test passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
