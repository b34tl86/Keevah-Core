"""Updating Keevah from System health: which releases are newer, what's in them, and asking the updater for one.

The backend runs as `keevah` and can't install anything. It writes a request into `UPDATE_DIR/request/`, and a
systemd path unit starts the root updater (scripts/update.sh, installed by scripts/install.sh). The updater writes
`UPDATE_DIR/status.json` and `update.log`, which only root can write, and the backend reads them back.

Only full release tags (vX.Y.Z) newer than pyproject.toml's version are offered.

Back up first (issue #31). Each update (now or scheduled) carries a backup choice, `{"mode": ...}`:
- "location": a full backup to the backup location, kept (out of retention) and labelled "Before update to X";
  with `also_download`, a copy waits to be downloaded too.
- "download": no location set up: a one-off encrypted backup to download (to the saved age key, or a public key
  given with the request). Update now only.
- "none": no backup, confirmed by the person and audited (system.update_backup_skipped). A schedule booked while
  backups weren't set up (`if_set_up`) takes one after all if they're set up by the time it runs.
A failed backup stops the update and changes nothing. A backup waiting to be downloaded pauses the update (step
"download") until the person has downloaded it and continues (`continue_update`), or cancels; after an hour it
stops. What was taken is kept as state "backup_for", so the result can show it once the update has run.
A scheduled update emails the super admins an hour before it runs, saying whether a backup will be taken.

Rolling back (#19, services/rollback.py) uses the same request file with "action": "rollback". An update's request
also names the backup taken first (recorded in the updater's history, for a rollback to restore) and whether to roll
the code back by itself when the new version fails its health check (state "auto_rollback", off by default). A
finished rollback, or an update the updater put back, is audited and emailed to the super admins.

A private repository needs a GitHub token (System health → Updates → GitHub access), kept encrypted as SystemSetting
"github_token". Only the backend uses it: checking fetches the release's tag into the checkout, so the updater
installs it from there and never needs the token. git gets the token from its environment through a credential
helper, so it is never on a command line or in a file.
"""
import json
import logging
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.fernet import InvalidToken
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.models import SystemSetting, User
from backend.services import audit_service, system_status
from backend.services.backup import runner as backups
from backend.services.crypto import decrypt_value, encrypt_value
from backend.services.scheduler import Job

log = logging.getLogger(__name__)

STATE_KEY = "updates"
TAG_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
GIT_TIMEOUT_SECONDS = 20
REQUEST_NAME = "update.json"
MAX_REQUEST_BYTES = 4096
LATE_AFTER = timedelta(minutes=10)  # a schedule this late (the server was off) is missed, never run late
NOT_PICKED_UP_AFTER = timedelta(minutes=5)
MIN_AHEAD = timedelta(minutes=1)
MAX_AHEAD = timedelta(days=30)
REMIND_BEFORE = timedelta(hours=1)  # the reminder email before a scheduled update
BACKUP_MODES = ("location", "download", "none")
AUTO_ROLLBACK_KEY = "auto_rollback"  # in the state: roll the code back by itself when an update fails its checks
NOT_SET_UP = "Backups aren't set up. Choose where they go in Settings → Backups, or choose another option."
UNREACHABLE = "Couldn't reach GitHub. Check the server's internet connection, then try again."
NO_ACCESS = ("GitHub didn't let this server in: the repository is private. Add a GitHub token under GitHub access "
             "below, then check again.")
TOKEN_REFUSED = ("GitHub didn't accept the GitHub token: it may have expired, or can't read the repository. Add a new "
                 "one under GitHub access below.")
TOKEN_SETTING = "github_token"
# Classic (ghp_...) and fine-grained (github_pat_...) tokens are letters, digits and "_". This only keeps out what
# can't be one, and anything that could break out of the credential helper's output.
TOKEN_RE = re.compile(r"^[A-Za-z0-9_]{20,255}$")
TOKEN_ENV = "KEEVAH_GITHUB_TOKEN"
# git runs this for github.com over HTTPS. It answers only "get", with the token from the environment.
_HELPER = f'!f() {{ test "$1" = get || exit 0; echo username=x-access-token; echo "password=${TOKEN_ENV}"; }}; f'
# What git (or GitHub) says when it was turned away rather than unable to connect.
_REFUSED = re.compile(r"authentication failed|could not read (username|password)|terminal prompts disabled|"
                      r"repository not found|returned error: 40[134]|permission denied|invalid username or password",
                      re.IGNORECASE)
_SECTION = re.compile(r"^## \[(\d+\.\d+\.\d+)\](?: - (\S+))?\s*$", re.MULTILINE)


class UpdateError(Exception):
    """Something went wrong, in words a super admin can act on."""


# ------------------------------------------------------------------ versions and notes


def parse_version(text: str | None) -> tuple[int, int, int] | None:
    match = TAG_RE.match(text or "")
    return tuple(int(part) for part in match.groups()) if match else None  # type: ignore[return-value]


def installed_version() -> str:
    return system_status.app_version()


def newer_releases(tags: list[str], installed: str) -> list[str]:
    """Release tags (vX.Y.Z, never a pre-release) newer than `installed`, newest first."""
    current = parse_version(installed) or (0, 0, 0)
    found = {tag: parse_version(tag) for tag in tags if tag.startswith("v")}
    newer = [tag for tag, version in found.items() if version and version > current]
    return sorted(newer, key=lambda tag: found[tag], reverse=True)


def release_notes(changelog: str, installed: str, latest: str) -> list[dict]:
    """CHANGELOG.md's sections for the versions after `installed`, up to `latest`, newest first."""
    low, high = parse_version(installed) or (0, 0, 0), parse_version(latest)
    if high is None:
        return []
    matches = list(_SECTION.finditer(changelog))
    notes = []
    for i, match in enumerate(matches):
        version = parse_version(match.group(1))
        if version is None or not low < version <= high:
            continue
        end = matches[i + 1].start() if i + 1 < len(matches) else len(changelog)
        notes.append({"version": match.group(1), "date": match.group(2),
                      "body": changelog[match.end():end].strip()})
    return sorted(notes, key=lambda note: parse_version(note["version"]), reverse=True)


# ------------------------------------------------------------------ git


def run_git(*args: str, token: str = "", timeout: int = GIT_TIMEOUT_SECONDS) -> str:
    """git in this checkout, as this process's user, never running the repository's hooks or asking for a password.
    With `token`, GitHub gets it (see the module docstring)."""
    config = ["-c", "core.hooksPath=/dev/null"]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    env.pop(TOKEN_ENV, None)
    if token:
        # The empty helper first drops any the server has set up, so only this token is tried.
        config += ["-c", "credential.helper=", "-c", f"credential.https://github.com.helper={_HELPER}"]
        env[TOKEN_ENV] = token
    try:
        done = subprocess.run(["git", *config, *args], cwd=system_status.PROJECT_DIR, env=env,
                              capture_output=True, text=True, timeout=timeout, check=True)
    except subprocess.TimeoutExpired as exc:
        raise UpdateError(UNREACHABLE) from exc
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        log.warning("Updates: git %s failed: %s", args[0], stderr[:500])
        if _REFUSED.search(stderr):
            raise UpdateError(TOKEN_REFUSED if token else NO_ACCESS) from exc
        raise UpdateError(UNREACHABLE) from exc
    except OSError as exc:  # no git on this machine
        raise UpdateError("This installation can't check for updates: git isn't installed.") from exc
    return done.stdout


def list_tags(token: str = "") -> list[str]:
    out = run_git("ls-remote", "--tags", "--refs", "origin", token=token)
    return [line.split("refs/tags/", 1)[1] for line in out.splitlines() if "refs/tags/" in line]


def changelog_at(tag: str, token: str = "") -> str:
    """The release's own CHANGELOG.md. Fetching one tag never changes the code that's running, and leaves the release
    in the checkout for the updater."""
    if parse_version(tag) is None:
        raise UpdateError(f"{tag} isn't a release.")
    run_git("fetch", "--no-tags", "origin", f"+refs/tags/{tag}:refs/tags/{tag}", token=token)
    return run_git("show", f"{tag}:CHANGELOG.md")


# ------------------------------------------------------------------ the GitHub token


def stored_token(db: Session) -> str:
    row = db.get(SystemSetting, TOKEN_SETTING)
    if row is None or not isinstance(row.value, dict) or not row.value.get("token_enc"):
        return ""
    try:
        return decrypt_value(row.value["token_enc"])
    except InvalidToken:
        log.warning("Updates: the stored GitHub token can't be decrypted (DB_ENCRYPT_KEY changed?); checking without")
        return ""


def token_state(db: Session) -> dict:
    """Whether there is one, and its last four characters; never the token."""
    token = stored_token(db)
    return {"configured": bool(token), "last4": token[-4:] if token else None}


def save_token(db: Session, token: str, user: User) -> None:
    """Stores it encrypted; the caller checks it with GitHub first, audits and commits."""
    value = {"token_enc": encrypt_value(token)}
    row = db.get(SystemSetting, TOKEN_SETTING)
    if row is None:
        db.add(SystemSetting(key=TOKEN_SETTING, value=value, updated_by=user.id))
    else:
        row.value = value
        row.updated_by = user.id


def remove_token(db: Session) -> bool:
    row = db.get(SystemSetting, TOKEN_SETTING)
    if row is None:
        return False
    db.delete(row)
    return True


# ------------------------------------------------------------------ the folder shared with the updater


def update_dir() -> Path | None:
    return Path(settings.update_dir) if settings.update_dir else None


def available() -> bool:
    folder = update_dir()
    return folder is not None and (folder / "request").is_dir()


def _read_json(path: Path) -> dict | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024:
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def read_run() -> dict | None:
    """The updater's last or current run: id, from, to, requested_by, step, outcome, detail, started/finished."""
    folder = update_dir()
    return _read_json(folder / "status.json") if folder else None


def log_tail(lines: int = 40) -> list[str]:
    folder = update_dir()
    if folder is None:
        return []
    try:
        text = (folder / "update.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return text.splitlines()[-lines:]


def pending_request() -> dict | None:
    folder = update_dir()
    return _read_json(folder / "request" / REQUEST_NAME) if folder else None


def write_request(tag: str, user_id: int | None, now: datetime, extra: dict | None = None) -> None:
    """Whole or not at all: written beside it, then renamed into place, so the updater never reads half a file.
    `extra`: the action ("update" or "rollback"), the backup taken first, automatic rollback, the restore's id."""
    folder = update_dir()
    if folder is None:
        raise UpdateError("Updates aren't set up on this installation.")
    requests = folder / "request"
    if requests.is_symlink() or not requests.is_dir():
        raise UpdateError("The updater's request folder is missing. Run the installer again.")
    body = json.dumps({"tag": tag, "requested_by": user_id, "at": now.isoformat(), **(extra or {})})
    handle, temp = tempfile.mkstemp(dir=requests, prefix=".update-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(body)
        os.replace(temp, requests / REQUEST_NAME)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


# ------------------------------------------------------------------ state


def read_state(db: Session) -> dict:
    row = db.get(SystemSetting, STATE_KEY)
    value = dict(row.value) if row and isinstance(row.value, dict) else {}
    return {"check": None, "scheduled": None, "preparing": None, "recorded_run": None, "backup_for": None, **value}


def _save_state(db: Session, state: dict, user: User | None = None) -> None:
    row = db.get(SystemSetting, STATE_KEY)
    if row is None:
        db.add(SystemSetting(key=STATE_KEY, value=state, updated_by=user.id if user else None))
    else:
        row.value = dict(state)  # a new dict, so the JSON column sees the change
        row.updated_by = user.id if user else row.updated_by


def _versions(tag: str) -> dict:
    return {"from": installed_version(), "to": tag.removeprefix("v")}


def check(db: Session, now: datetime | None = None) -> dict:
    """Ask GitHub for the newest release, and read what's in the ones between. Stored for the page and the alert."""
    now = now or utcnow()
    state = read_state(db)
    previous = state["check"] or {}
    installed = installed_version()
    token = stored_token(db)
    try:
        newer = newer_releases(list_tags(token), installed)
        latest = newer[0] if newer else None
        notes = release_notes(changelog_at(latest, token), installed, latest) if latest else []
        result = {"at": now.isoformat(), "ok": True, "error": None, "last_ok_at": now.isoformat(),
                  "latest": latest.removeprefix("v") if latest else None, "notes": notes}
    except UpdateError as exc:
        result = {**previous, "at": now.isoformat(), "ok": False, "error": str(exc),
                  "last_ok_at": previous.get("last_ok_at"), "latest": previous.get("latest"),
                  "notes": previous.get("notes", [])}
    state["check"] = result
    _save_state(db, state)
    db.commit()
    return result


def latest_offered(state: dict) -> str | None:
    """The newest release from the last check, if it's still newer than what's installed (it isn't, after updating)."""
    latest = (state.get("check") or {}).get("latest")
    installed = parse_version(installed_version()) or (0, 0, 0)
    version = parse_version(latest)
    return latest if version and version > installed else None


def busy(state: dict) -> bool:
    """Preparing (backing up, or waiting for the updater) or the updater is running."""
    preparing = state.get("preparing")
    if preparing and not preparing.get("error"):
        return True
    run = read_run()
    return bool(run and not run.get("outcome"))


def default_choice(db: Session) -> dict:
    """What an update does when no choice was given (a schedule booked before #31): back up when backups are set
    up."""
    return {"mode": "location"} if backups.configured(db) else {"mode": "none", "if_set_up": True}


def backup_label(tag: str) -> str:
    return f"Before update to {tag.removeprefix('v')}"


def _will_back_up(choice: dict, configured: bool) -> bool:
    return choice.get("mode") in ("location", "download") or bool(choice.get("if_set_up") and configured)


def start(db: Session, user: User | None, tag: str, *, now: datetime, trigger: str = "requested",
          backup: dict | None = None) -> None:
    """Marks the update as preparing and audits it; `prepare` (a background task, or the scheduler) does the work."""
    state = read_state(db)
    choice = backup or default_choice(db)
    state["preparing"] = {"tag": tag, "at": now.isoformat(), "by": user.id if user else None, "backup": choice,
                          "step": "backing_up" if _will_back_up(choice, backups.configured(db)) else "requesting",
                          "error": None}
    state["scheduled"] = None
    _save_state(db, state, user)
    audit_service.record(db, "system.update_started", actor=user, tenant_id=None,
                         details={**_versions(tag), "trigger": trigger, "backup": choice.get("mode")})
    db.commit()


def _take_backup(session_factory: Callable[[], Session], tag: str, user_id: int | None, now: datetime,
                 choice: dict) -> tuple[dict | None, str | None]:
    """The backup before the update, as chosen. Returns (what was taken, error); both None when none is taken."""
    with session_factory() as db:
        configured = backups.configured(db)
        user = db.get(User, user_id) if user_id is not None else None
        name = (user.full_name or user.email) if user else None
    mode = choice.get("mode")
    if mode == "none" and choice.get("if_set_up") and configured:
        mode = "location"
    if mode not in ("location", "download"):
        return None, None
    if mode == "location" and not configured:
        return None, f"The backup couldn't be taken, so nothing was changed: {NOT_SET_UP}"
    destination = ("both" if choice.get("also_download") else "location") if mode == "location" else "download"
    label = backup_label(tag)
    manual = backups.BackupOptions(destination=destination, label=label, keep=mode == "location", user_id=user_id,
                                   user_name=name)
    result = backups.run_backup(session_factory, None, now, trigger="update", requested_by=user_id, manual=manual,
                                recipient=choice.get("recipient") or None)
    if result is None:
        return None, "A backup was already running. Try the update again in a few minutes."
    if not result.ok:
        return None, f"The backup failed, so nothing was changed: {result.detail}"
    kept = False
    if result.saved and result.name:
        with session_factory() as db:
            record = backups.record_for(db, result.name, result.where)
            kept = bool(record and record.kept)
    taken = {"version": tag.removeprefix("v"), "name": result.name, "label": label, "at": now.isoformat(),
             "where": result.where if result.saved else None, "kept": kept,
             "download": ({"name": result.name, "sha256": result.sha256, "size_bytes": result.size_bytes}
                          if result.download else None)}
    return taken, None


def _update_extra(state: dict, taken: dict | None) -> dict:
    """What the updater records and does beside the tag: the backup in the location (the one a rollback can
    restore), and whether to roll the code back by itself when the new version fails its health check."""
    return {"action": "update", "backup": taken["name"] if taken and taken.get("where") else None,
            "auto_rollback": bool(state.get(AUTO_ROLLBACK_KEY))}


def prepare(session_factory: Callable[[], Session], tag: str, user_id: int | None, now: datetime) -> None:
    """Back up as chosen, then hand the request to the updater. A failed backup changes nothing; a backup waiting
    to be downloaded pauses the update until it's downloaded (`continue_update`)."""
    with session_factory() as db:
        choice = (read_state(db).get("preparing") or {}).get("backup") or default_choice(db)
    taken, error = _take_backup(session_factory, tag, user_id, now, choice)
    waiting = bool(taken and taken.get("download"))
    if error is None and not waiting:
        with session_factory() as db:
            extra = _update_extra(read_state(db), taken)
        try:
            write_request(tag, user_id, now, extra)
        except UpdateError as exc:
            error = str(exc)
    with session_factory() as db:
        state = read_state(db)
        preparing = state.get("preparing") or {"tag": tag, "at": now.isoformat(), "by": user_id}
        step = "stopped" if error else "download" if waiting else "waiting"
        state["preparing"] = {**preparing, "step": step, "error": error,
                              "requested_at": now.isoformat() if step == "waiting" else None,
                              "backed_up_at": now.isoformat() if taken else None}
        if taken:
            state["backup_for"] = taken
        _save_state(db, state)
        if error:
            actor = db.get(User, user_id) if user_id is not None else None
            audit_service.record(db, "system.update_failed", actor=actor, tenant_id=None, outcome="failure",
                                 details={**_versions(tag), "detail": error})
        db.commit()


def continue_update(db: Session, user: User, now: datetime) -> None:
    """After the backup was downloaded: hand the request to the updater."""
    state = read_state(db)
    preparing = state.get("preparing") or {}
    if preparing.get("step") != "download" or preparing.get("error"):
        raise UpdateError("No update is waiting for its backup to be downloaded.")
    waiting = ((state.get("backup_for") or {}).get("download") or {}).get("name")
    if waiting and backups.waiting_download(waiting) is not None:
        raise UpdateError("Download the backup first. The update carries on once you have it.")
    write_request(preparing["tag"], user.id, now, _update_extra(state, state.get("backup_for")))
    state["preparing"] = {**preparing, "step": "waiting", "requested_at": now.isoformat()}
    _save_state(db, state, user)
    db.commit()


def cancel_preparing(db: Session, user: User) -> bool:
    """Cancel an update waiting for its backup to be downloaded, or dismiss one that stopped. The backup stays."""
    state = read_state(db)
    preparing = state.get("preparing")
    if not preparing or (preparing.get("step") != "download" and not preparing.get("error")):
        return False
    state["preparing"] = None
    _save_state(db, state, user)
    if not preparing.get("error"):
        audit_service.record(db, "system.update_cancelled", actor=user, tenant_id=None,
                             details={**_versions(preparing["tag"]), "detail": "Cancelled after the backup."})
    db.commit()
    return True


def schedule(db: Session, user: User, tag: str, at: datetime, *, now: datetime, backup: dict | None = None) -> None:
    state = read_state(db)
    choice = backup or default_choice(db)
    state["scheduled"] = {"tag": tag, "at": at.isoformat(), "by": user.id, "backup": choice,
                          "booked_at": now.isoformat(), "reminded": at - now <= REMIND_BEFORE}
    _save_state(db, state, user)
    audit_service.record(db, "system.update_scheduled", actor=user, tenant_id=None,
                         details={**_versions(tag), "at": at.isoformat(), "backup": choice.get("mode")})
    db.commit()


def cancel(db: Session, user: User) -> bool:
    state = read_state(db)
    scheduled = state.get("scheduled")
    if not scheduled:
        return False
    state["scheduled"] = None
    _save_state(db, state, user)
    audit_service.record(db, "system.update_cancelled", actor=user, tenant_id=None,
                         details={**_versions(scheduled["tag"]), "at": scheduled["at"]})
    db.commit()
    return True


def backup_sentence(choice: dict | None, configured: bool, where: str | None) -> str:
    """What happens about a backup, in a sentence, for the reminder email."""
    choice = choice or {}
    if choice.get("mode") == "location":
        return f"A full backup is taken first, to {where or 'the backup location'}. If it fails, nothing is changed."
    if choice.get("if_set_up"):
        if configured:
            return f"A full backup is taken first, to {where or 'the backup location'}."
        return ("Backups aren't set up, so no backup will be taken first, and there will be no way back. Set them up "
                "in Settings → Backups before then, and one is taken first.")
    return "No backup will be taken first: it was booked without one."


def _remind(db: Session, scheduled: dict) -> None:
    """The email an hour before a scheduled update. Never raises."""
    from backend.services.backup.targets import describe
    from backend.services.notifications import Notice, notify_operators
    from backend.services.public_links import public_url

    try:
        configured = backups.configured(db)
        where = None
        if configured:
            try:
                where = describe(backups.current_target(db))
            except Exception:  # an unreachable share still has a name in Settings → Backups
                where = None
        at = datetime.fromisoformat(scheduled["at"])
        unsafe = not configured and scheduled.get("backup", {}).get("mode") != "location"
        notice = Notice(
            subject=f"Keevah {scheduled['tag'].removeprefix('v')} is installed in an hour",
            severity="warning" if unsafe else "info",
            lines=[f"Keevah {scheduled['tag'].removeprefix('v')} will be installed at {at:%d %b %H:%M} UTC. "
                   "The dashboard is unavailable for a minute or two, and calls go to the fallback extension "
                   "while Keevah restarts.",
                   backup_sentence(scheduled.get("backup"), configured, where),
                   "To change or cancel it, open System health → Updates."],
            link=public_url("/system#updates"))
        notify_operators(db, notice)
    except Exception:
        log.exception("Updates: couldn't send the reminder for the scheduled update")


_OUTCOME_ACTIONS = {"succeeded": "system.update_succeeded", "rolled_back": "system.update_rolled_back",
                    "failed": "system.update_failed"}


def _started_since(started_at: str | None, requested_at: str | None) -> bool:
    """Whether the updater's run began at or after the request. The updater writes its start to the second and the
    request has fractions of one, so they're compared as times, to the second: as text, a run that began in the same
    second as the request looked older, and the update was reported as never started."""
    if not started_at or not requested_at:
        return False
    try:
        started = datetime.fromisoformat(started_at).replace(tzinfo=None)
        requested = datetime.fromisoformat(requested_at).replace(tzinfo=None, microsecond=0)
    except ValueError:
        return False
    return started >= requested


def tick(session_factory: Callable[[], Session], now: datetime) -> None:
    """Every 30 seconds: start a schedule that's due (or call it missed), remind about one an hour ahead, stop an
    update whose backup wasn't downloaded within the hour, and audit each finished run once."""
    due = None
    with session_factory() as db:
        state = read_state(db)
        changed = False

        scheduled = state.get("scheduled")
        if scheduled:
            at = datetime.fromisoformat(scheduled["at"])
            if now - at > LATE_AFTER:
                state["scheduled"] = None
                changed = True
                actor = db.get(User, scheduled["by"]) if scheduled.get("by") is not None else None
                audit_service.record(db, "system.update_missed", actor=actor, tenant_id=None, outcome="failure",
                                     details={**_versions(scheduled["tag"]), "at": scheduled["at"]})
            elif now >= at:
                due = scheduled
            elif not scheduled.get("reminded", True) and at - now <= REMIND_BEFORE:
                state["scheduled"] = {**scheduled, "reminded": True}
                changed = True
                _remind(db, scheduled)

        run = read_run()
        notice = None
        if run and run.get("outcome") in _OUTCOME_ACTIONS and run.get("id") != state.get("recorded_run"):
            state["recorded_run"] = run.get("id")
            changed = True
            actor = db.get(User, run["requested_by"]) if isinstance(run.get("requested_by"), int) else None
            ok = run["outcome"] == "succeeded"
            details = {"from": run.get("from"), "to": run.get("to"), "detail": run.get("detail")}
            if run.get("action") == "rollback":
                audit_service.record(db, "system.rollback_succeeded" if ok else "system.rollback_failed",
                                     actor=actor, tenant_id=None, outcome="success" if ok else "failure",
                                     details=details)
                notice = (f"Keevah is back on {run.get('to')}" if ok else
                          f"Keevah couldn't roll back to {run.get('to')}",
                          [run.get("detail") or "", "See Settings → Version, and the log in System health."],
                          "info" if ok else "critical")
            else:
                audit_service.record(db, _OUTCOME_ACTIONS[run["outcome"]], actor=actor, tenant_id=None,
                                     outcome="success" if ok else "failure", details=details)
                if run["outcome"] == "rolled_back":
                    notice = (f"The update to Keevah {run.get('to')} failed, so {run.get('from')} was put back",
                              [run.get("detail") or "", "See the log on System health → Updates."], "warning")

        preparing = state.get("preparing")
        if preparing and not preparing.get("error"):
            requested_at = preparing.get("requested_at")
            started = bool(run and run.get("id")) and _started_since(run.get("started_at"), requested_at)
            backed_up_at = preparing.get("backed_up_at")
            if started:
                state["preparing"] = None
                changed = True
            elif requested_at and now - datetime.fromisoformat(requested_at) > NOT_PICKED_UP_AFTER:
                state["preparing"] = {**preparing, "step": "stopped",
                                      "error": "The updater didn't start. On the server, check keevah-update.path "
                                               "is running: systemctl status keevah-update.path"}
                changed = True
            elif preparing.get("step") == "download" and backed_up_at and \
                    now - datetime.fromisoformat(backed_up_at) > backups.DOWNLOAD_FOR:
                state["preparing"] = {**preparing, "step": "stopped",
                                      "error": "The backup wasn't downloaded within an hour, so nothing was changed. "
                                               "Start the update again."}
                changed = True

        if changed:
            _save_state(db, state)
            db.commit()
        if notice:
            _tell(db, *notice)
        if due:
            actor = db.get(User, due["by"]) if due.get("by") is not None else None
            start(db, actor, due["tag"], now=now, trigger="scheduled", backup=due.get("backup"))
    if due:
        prepare(session_factory, due["tag"], due.get("by"), now)


# ------------------------------------------------------------------ rolling back (#19; see services/rollback.py)


def _tell(db: Session, subject: str, lines: list[str], severity: str = "info") -> None:
    """Email every super admin, the way outage alerts go (the alert engine's delivery). Never raises."""
    from backend.services.notifications import Notice, notify_operators
    from backend.services.public_links import public_url

    try:
        notify_operators(db, Notice(subject=subject, lines=[line for line in lines if line], severity=severity,
                                    link=public_url("/settings/version")))
    except Exception:
        log.exception("Updates: couldn't email the super admins: %s", subject)


def tell_later(session_factory: Callable[[], Session], subject: str, lines: list[str], severity: str = "info") -> None:
    """`_tell` as a background task, after the request is answered."""
    with session_factory() as db:
        _tell(db, subject, lines, severity)


def request_rollback(db: Session, user: User, version: str, *, data: str, backup: str | None,
                     restore_id: str | None, now: datetime) -> None:
    """Ask the updater for the earlier version (it checks again that it was installed here), and audit it. The
    caller has checked the version is on offer, the data choice, and the backup (when restoring)."""
    tag = f"v{version}"
    write_request(tag, user.id, now, {"action": "rollback", "restore": restore_id})
    state = read_state(db)
    state["preparing"] = {"tag": tag, "action": "rollback", "data": data, "at": now.isoformat(), "by": user.id,
                          "backup": None, "step": "waiting", "error": None, "requested_at": now.isoformat()}
    state["scheduled"] = None
    _save_state(db, state, user)
    audit_service.record(db, "system.rollback_requested", actor=user, actor_role="super_admin", tenant_id=None,
                         details={"from": installed_version(), "to": version, "data": data,
                                  "backup": backup if data == "restore" else None})
    db.commit()


def set_auto_rollback(db: Session, user: User, enabled: bool) -> None:
    state = read_state(db)
    if bool(state.get(AUTO_ROLLBACK_KEY)) == enabled:
        return
    state[AUTO_ROLLBACK_KEY] = enabled
    _save_state(db, state, user)
    audit_service.record(db, "system.auto_rollback_changed", actor=user, actor_role="super_admin", tenant_id=None,
                         details={"enabled": enabled})
    db.commit()


def jobs(session_factory: Callable[[], Session]) -> list[Job]:
    """Only where the installer set the updater up."""
    if not available():
        return []

    def daily_check() -> None:
        with session_factory() as db:
            check(db)

    return [Job("updates.tick", lambda: tick(session_factory, utcnow()), every=timedelta(seconds=30)),
            Job("updates.check", daily_check, every=timedelta(hours=24))]
