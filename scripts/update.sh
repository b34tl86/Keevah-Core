#!/usr/bin/env bash
# Keevah's updater: installs the release that System health asked for, or rolls back to a version installed before
# (Settings → Version), checks Keevah is healthy afterwards, and puts the old version back if the installer fails.
#
# scripts/install.sh copies this file to /usr/local/lib/keevah/keevah-update, root's own copy, so the keevah user
# can't change what root runs. keevah-update.path starts keevah-update.service, which runs it as root, when the
# backend writes request/update.json:
#
#   UPDATE_DIR/request/update.json   the backend (user keevah):
#       {"tag": "v1.5.0", "requested_by": 7, "at": "...", "action": "update", "backup": "<archive>",
#        "auto_rollback": false}
#       {"tag": "v1.4.0", "requested_by": 7, "at": "...", "action": "rollback", "restore": "<restore id>"}
#   UPDATE_DIR/status.json           the run's step and outcome                         this script (root)
#   UPDATE_DIR/update.log            everything it and the installer printed            this script (root)
#   UPDATE_DIR/history.json          each version installed: when, who, the backup first  this script (root)
#
# An update installs only a full release tag (vX.Y.Z) newer than the installed version. A rollback installs only an
# older version listed in history.json, which only root writes. git runs as keevah, with the repository's hooks
# off. The request is never read through a link. A private repository's GitHub token stays with the backend: the
# release's tag is already in the checkout when the dashboard offers it.
#
# After the installer, Keevah must answer and its services must be running (the health check). An update that
# fails it is put back by itself when the request says auto_rollback (the code only; the data is kept). A rollback
# that asks to restore the backup taken before the update hands it to the restore helper (keevah-restore), which
# stops Keevah, swaps the checked backup in and starts it again.
#
# Everything is inside main(), so the installer can replace this file while it runs.
set -Eeuo pipefail

# Reads the request without following a link or waiting on a pipe, deletes it, and prints
# "ACTION TAG USER_ID BACKUP RESTORE AUTO" ("-" for a value that isn't valid). Prints nothing when there's no plain
# file to read. A request without an action is an update.
READ_REQUEST_PY='
import json, os, re, stat, sys
path = sys.argv[1]
try:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
except OSError:
    try:
        os.unlink(path)  # a link, say: removed, never followed
    except OSError:
        pass
    sys.exit(0)
try:
    plain = stat.S_ISREG(os.fstat(fd).st_mode)
    data = os.read(fd, 4097) if plain else b""
finally:
    os.close(fd)
    os.unlink(path)
if not plain or len(data) > 4096:
    sys.exit(0)
try:
    request = json.loads(data)
except ValueError:
    request = {}
if not isinstance(request, dict):
    request = {}
def pick(key, pattern):
    value = request.get(key)
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else "-"
action = request.get("action", "update")
action = action if action in ("update", "rollback") else "-"
tag = pick("tag", r"v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}")
by = request.get("requested_by")
by = str(by) if isinstance(by, int) and not isinstance(by, bool) else "-"
backup = pick("backup", r"keevah-backup-[0-9]{8}T[0-9]{6}Z\.tar\.gz\.age")
restore = pick("restore", r"[0-9a-f]{16}")
auto = "1" if request.get("auto_rollback") is True else "0"
print(action, tag, by, backup, restore, auto)
'

# Writes status.json whole: beside it, then renamed into place.
WRITE_STATUS_PY='
import json, os, sys, tempfile
from datetime import datetime, timezone
folder, run_id, frm, to, by, started, action, step, outcome, detail = sys.argv[1:11]
status = {"id": run_id, "action": action, "from": frm or None, "to": to or None,
          "requested_by": int(by) if by.isdigit() else None,
          "step": step, "outcome": outcome or None, "detail": detail or None, "started_at": started,
          "finished_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") if outcome else None}
handle, temp = tempfile.mkstemp(dir=folder, prefix=".status-", suffix=".tmp")
with os.fdopen(handle, "w") as out:
    json.dump(status, out)
os.chmod(temp, 0o644)
os.replace(temp, os.path.join(folder, "status.json"))
'

# history.json: "has VERSION" exits 0 when that version was installed here before; "add VERSION HOW BY BACKUP FROM"
# records an install (the first one also records FROM, the version that was there before). The last 20 are kept.
HISTORY_PY='
import json, os, sys, tempfile
from datetime import datetime, timezone
folder, mode = sys.argv[1:3]
path = os.path.join(folder, "history.json")
try:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd) as source:
        found = json.loads(source.read(256 * 1024))
    installs = found.get("installs") if isinstance(found, dict) else None
    installs = [i for i in installs if isinstance(i, dict)] if isinstance(installs, list) else []
except (OSError, ValueError):
    installs = []
if mode == "has":
    sys.exit(0 if any(i.get("version") == sys.argv[3] for i in installs) else 1)
version, how, by, backup, before = sys.argv[3:8]
if not installs and before and before != version:
    installs.append({"version": before, "at": None, "by": None, "how": "before", "backup": None})
entry = {"version": version, "at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"),
         "by": int(by) if by.isdigit() else None, "how": how, "backup": backup or None}
if installs and installs[-1].get("version") == version:
    installs[-1] = entry  # the installer noted it already (without the backup), or it was installed again
else:
    installs.append(entry)
handle, temp = tempfile.mkstemp(dir=folder, prefix=".history-", suffix=".tmp")
with os.fdopen(handle, "w") as out:
    json.dump({"installs": installs[-20:]}, out)
os.chmod(temp, 0o644)
os.replace(temp, path)
'

# Hands a checked backup to the restore helper: request/restore.json, written whole.
WRITE_RESTORE_REQUEST_PY='
import json, os, sys, tempfile
from datetime import datetime, timezone
folder, run_id, by = sys.argv[1:4]
body = {"id": run_id, "requested_by": int(by) if by.isdigit() else None,
        "at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")}
handle, temp = tempfile.mkstemp(dir=folder, prefix=".restore-", suffix=".tmp")
with os.fdopen(handle, "w") as out:
    json.dump(body, out)
os.replace(temp, os.path.join(folder, "restore.json"))
'

# The restore helper's outcome for run ID ("succeeded", "failed", "rolled_back"), then a tab and its detail; nothing
# while it hasn't finished.
RESTORE_OUTCOME_PY='
import json, os, sys
try:
    fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd) as source:
        status = json.loads(source.read(65536))
except (OSError, ValueError):
    sys.exit(0)
if isinstance(status, dict) and status.get("id") == sys.argv[2] and status.get("outcome"):
    print(str(status["outcome"]) + "\t" + " ".join(str(status.get("detail") or "").split()))
'

main() {
    local app_dir=${KEEVAH_APP_DIR:-/opt/keevah}
    local update_dir=${KEEVAH_UPDATE_DIR:-/var/lib/keevah-update}
    local service_user=${KEEVAH_SERVICE_USER-keevah}
    local service_home=${KEEVAH_SERVICE_HOME:-/var/lib/keevah}
    local health_tries=${KEEVAH_HEALTH_TRIES:-45}
    local restore_tries=${KEEVAH_RESTORE_TRIES:-1800}
    local request=$update_dir/request/update.json
    local run_id started action tag by backup restore auto from to previous restore_detail=""

    [ -e "$request" ] || [ -L "$request" ] || return 0

    # One run at a time.
    exec 9>"$update_dir/.lock"
    flock -n 9 || return 0

    read -r action tag by backup restore auto < <(python3 -I -c "$READ_REQUEST_PY" "$request") || true
    [ -n "${tag:-}" ] || return 0

    run_id=$(date -u +%Y%m%dT%H%M%SZ)
    started=$(date -u +%Y-%m-%dT%H:%M:%S)
    from=$(sed -n 's/^version = "\(.*\)"$/\1/p' "$app_dir/pyproject.toml" | head -n 1)
    to=${tag#v}
    [ "$tag" = - ] && to=""
    [ "$by" = - ] && by=""
    [ "$backup" = - ] && backup=""
    [ "$restore" = - ] && restore=""

    : >"$update_dir/update.log"
    chmod 644 "$update_dir/update.log"
    exec >>"$update_dir/update.log" 2>&1

    status() { python3 -I -c "$WRITE_STATUS_PY" "$update_dir" "$run_id" "$from" "$to" "$by" "$started" "$action" "$@"; }
    installs() { python3 -I -c "$HISTORY_PY" "$update_dir" "$@"; }
    say() { printf '%s %s\n' "$(date -u +%H:%M:%S)" "$*"; }
    fail() { say "$1"; trap - ERR; status done failed "$1"; exit 1; }
    as_app() {
        if [ -n "$service_user" ]; then
            (cd "$app_dir" && runuser -u "$service_user" -- env HOME="$service_home" "$@")
        else
            (cd "$app_dir" && "$@")
        fi
    }
    git_app() { as_app env GIT_TERMINAL_PROMPT=0 git -c core.hooksPath=/dev/null "$@"; }
    newer() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -n 1)" = "$1" ]; }
    run_installer() { bash "$app_dir/scripts/install.sh" </dev/null; }
    # Keevah answers (a public page that reads the database), and its services are running.
    healthy() {
        if [ -n "${KEEVAH_HEALTH_CMD:-}" ]; then bash -c "$KEEVAH_HEALTH_CMD"; return; fi
        local i
        for i in $(seq 1 "$health_tries"); do
            if curl -fs -o /dev/null --max-time 3 http://127.0.0.1:8000/auth/options; then break; fi
            sleep 2
        done
        curl -fs -o /dev/null --max-time 3 http://127.0.0.1:8000/auth/options || { say "Keevah doesn't answer."; return 1; }
        systemctl is-active --quiet keevah-backend || { say "keevah-backend isn't running."; return 1; }
        if systemctl is-enabled --quiet keevah-telephony 2>/dev/null; then
            systemctl is-active --quiet keevah-telephony || { say "keevah-telephony isn't running."; return 1; }
        fi
    }
    # Back to the version that was running, with its installer. Returns non-zero when that fails too.
    put_back() { git_app checkout -q --detach "$previous" && run_installer; }
    restore_backup() {
        local i found
        python3 -I -c "$WRITE_RESTORE_REQUEST_PY" "$update_dir/request" "$restore" "$by"
        for i in $(seq 1 "$restore_tries"); do
            found=$(python3 -I -c "$RESTORE_OUTCOME_PY" "$update_dir/restore-status.json" "$restore")
            case ${found%%$'\t'*} in
                succeeded) return 0 ;;
                failed | rolled_back)
                    restore_detail=${found#*$'\t'}
                    restore_detail=${restore_detail%.}
                    return 1
                    ;;
            esac
            sleep 2
        done
        restore_detail="The restore helper didn't finish. On the server: systemctl status keevah-restore.path"
        return 1
    }

    trap 'status done failed "The updater stopped unexpectedly. See the log." || true' ERR

    if [ "$action" = rollback ]; then
        say "Roll back to ${tag} asked for (user ${by:-unknown}). Installed: ${from:-unknown}."
        status checking "" ""
        [ "$tag" != - ] || fail "That isn't a version Keevah can roll back to."
        newer "$from" "$to" || fail "Keevah $from is installed, and $tag isn't older."
        installs has "$to" || fail "Keevah $to wasn't installed on this server before, so Keevah can't roll back to it."
    else
        [ "$action" = update ] || action=update
        say "Update to ${tag} asked for (user ${by:-unknown}). Installed: ${from:-unknown}."
        status fetching "" ""
        [ "$tag" != - ] || fail "That isn't a release Keevah can install."
        newer "$to" "$from" || fail "Keevah $from is installed, and $tag isn't newer."

        # The dashboard fetched the release's tag when it checked, with its GitHub token for a private repository,
        # so a fetch that fails here (no token here, or GitHub down) is fine while the tag is already in the checkout.
        say "Getting the releases from GitHub"
        git_app fetch --tags --force origin ||
            say "Couldn't reach GitHub from the updater (normal for a private repository). Using the release the dashboard downloaded."
    fi
    git_app rev-parse -q --verify "refs/tags/$tag^{commit}" >/dev/null ||
        fail "Couldn't get the release $tag from GitHub. Check for updates on System health, then try again."
    if [ -n "$(git_app status --porcelain --untracked-files=no)" ]; then
        fail "The code on the server has local changes, so it wasn't changed. Run: git -C $app_dir status"
    fi
    previous=$(git_app rev-parse HEAD)
    git_app checkout -q --detach "refs/tags/$tag^{commit}" || fail "Couldn't switch to $tag."

    say "Installing $tag"
    status installing "" ""
    if ! run_installer; then
        say "The installer failed. Putting $from back."
        status rolling_back "" ""
        if put_back; then
            say "Keevah $from is back."
            status done rolled_back "The installer failed, so Keevah $from was put back. See the log."
            return 0
        fi
        fail "The installer failed, and putting $from back failed too. Run the installer by hand: sudo bash $app_dir/scripts/install.sh"
    fi

    if [ "$action" = rollback ] && [ -n "$restore" ]; then
        say "Restoring the backup taken before the update"
        status restoring "" ""
        if ! restore_backup; then
            installs add "$to" rollback "$by" "" "$from"
            fail "Keevah $to is installed, but the backup wasn't restored: ${restore_detail:-see the log}. Check Settings → Backups → Restore."
        fi
        say "The backup is restored."
    fi

    say "Checking Keevah is healthy"
    status health "" ""
    if healthy; then
        if [ "$action" = rollback ]; then
            installs add "$to" rollback "$by" "" "$from"
            say "Rolled back to $to."
            status done succeeded "Rolled back to Keevah $to."
        else
            installs add "$to" update "$by" "$backup" "$from"
            say "Updated to $to."
            status done succeeded "Updated to $to."
        fi
        return 0
    fi

    if [ "$action" = rollback ] || [ "$auto" = 1 ]; then
        say "Keevah $to didn't pass its health check. Putting $from back (the data is kept)."
        status rolling_back "" ""
        if put_back; then
            say "Keevah $from is back."
            if [ "$action" = rollback ]; then
                status done rolled_back "Keevah $to didn't pass its health check, so Keevah $from was put back. See the log."
            else
                status done rolled_back "Keevah $to didn't pass its health check, so Keevah $from was put back automatically. The data was kept. See the log."
            fi
            return 0
        fi
        fail "Keevah $to didn't pass its health check, and putting $from back failed too. Run the installer by hand: sudo bash $app_dir/scripts/install.sh"
    fi
    installs add "$to" update "$by" "$backup" "$from"
    say "Keevah $to is installed, but it didn't pass its health check."
    status done failed "Keevah $to is installed, but it didn't pass its health check. See the log, or roll back from Settings → Version."
}

main "$@"
exit
