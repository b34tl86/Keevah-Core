#!/usr/bin/env bash
# Keevah's updater: installs the release that System health asked for, and puts the old version back if the
# installer fails.
#
# scripts/install.sh copies this file to /usr/local/lib/keevah/keevah-update, root's own copy, so the keevah user
# can't change what root runs. keevah-update.path starts keevah-update.service, which runs it as root, when the
# backend writes request/update.json:
#
#   UPDATE_DIR/request/update.json   {"tag": "v1.5.0", "requested_by": 7, "at": "..."}  the backend (user keevah)
#   UPDATE_DIR/status.json           the run's step and outcome                         this script (root)
#   UPDATE_DIR/update.log            everything it and the installer printed            this script (root)
#
# Only a full release tag (vX.Y.Z) newer than the installed version is installed. git runs as keevah, with the
# repository's hooks off. The request is never read through a link. A private repository's GitHub token stays with
# the backend: the release's tag is already in the checkout when the dashboard offers it.
#
# Everything is inside main(), so the installer can replace this file while it runs.
set -Eeuo pipefail

# Reads the request without following a link or waiting on a pipe, deletes it, and prints "TAG USER_ID" ("-" for a
# value that isn't valid). Prints nothing when there's no plain file to read.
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
tag = request.get("tag") if isinstance(request, dict) else None
by = request.get("requested_by") if isinstance(request, dict) else None
tag = tag if isinstance(tag, str) and re.fullmatch(r"v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", tag) else "-"
by = str(by) if isinstance(by, int) and not isinstance(by, bool) else "-"
print(tag, by)
'

# Writes status.json whole: beside it, then renamed into place.
WRITE_STATUS_PY='
import json, os, sys, tempfile
from datetime import datetime, timezone
folder, run_id, frm, to, by, started, step, outcome, detail = sys.argv[1:10]
status = {"id": run_id, "from": frm or None, "to": to or None, "requested_by": int(by) if by.isdigit() else None,
          "step": step, "outcome": outcome or None, "detail": detail or None, "started_at": started,
          "finished_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds") if outcome else None}
handle, temp = tempfile.mkstemp(dir=folder, prefix=".status-", suffix=".tmp")
with os.fdopen(handle, "w") as out:
    json.dump(status, out)
os.chmod(temp, 0o644)
os.replace(temp, os.path.join(folder, "status.json"))
'

main() {
    local app_dir=${KEEVAH_APP_DIR:-/opt/keevah}
    local update_dir=${KEEVAH_UPDATE_DIR:-/var/lib/keevah-update}
    local service_user=${KEEVAH_SERVICE_USER-keevah}
    local service_home=${KEEVAH_SERVICE_HOME:-/var/lib/keevah}
    local request=$update_dir/request/update.json
    local run_id started tag by from to previous

    [ -e "$request" ] || [ -L "$request" ] || return 0

    # One run at a time.
    exec 9>"$update_dir/.lock"
    flock -n 9 || return 0

    read -r tag by < <(python3 -I -c "$READ_REQUEST_PY" "$request") || true
    [ -n "${tag:-}" ] || return 0

    run_id=$(date -u +%Y%m%dT%H%M%SZ)
    started=$(date -u +%Y-%m-%dT%H:%M:%S)
    from=$(sed -n 's/^version = "\(.*\)"$/\1/p' "$app_dir/pyproject.toml" | head -n 1)
    to=${tag#v}
    [ "$tag" = - ] && to=""
    [ "$by" = - ] && by=""

    : >"$update_dir/update.log"
    chmod 644 "$update_dir/update.log"
    exec >>"$update_dir/update.log" 2>&1

    status() { python3 -I -c "$WRITE_STATUS_PY" "$update_dir" "$run_id" "$from" "$to" "$by" "$started" "$@"; }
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

    trap 'status done failed "The updater stopped unexpectedly. See the log." || true' ERR

    say "Update to ${tag} asked for (user ${by:-unknown}). Installed: ${from:-unknown}."
    status fetching "" ""
    [ "$tag" != - ] || fail "That isn't a release Keevah can install."
    newer "$to" "$from" || fail "Keevah $from is installed, and $tag isn't newer."

    # The dashboard fetched the release's tag when it checked, with its GitHub token for a private repository, so a
    # fetch that fails here (no token here, or GitHub down) is fine while the tag is already in the checkout.
    say "Getting the releases from GitHub"
    git_app fetch --tags --force origin ||
        say "Couldn't reach GitHub from the updater (normal for a private repository). Using the release the dashboard downloaded."
    git_app rev-parse -q --verify "refs/tags/$tag^{commit}" >/dev/null ||
        fail "Couldn't get the release $tag from GitHub. Check for updates on System health, then try again."
    if [ -n "$(git_app status --porcelain --untracked-files=no)" ]; then
        fail "The code on the server has local changes, so it wasn't updated. Run: git -C $app_dir status"
    fi
    previous=$(git_app rev-parse HEAD)
    git_app checkout -q --detach "refs/tags/$tag^{commit}" || fail "Couldn't switch to $tag."

    say "Installing $tag"
    status installing "" ""
    if bash "$app_dir/scripts/install.sh" </dev/null; then
        say "Updated to $to."
        status done succeeded "Updated to $to."
        return 0
    fi

    say "The installer failed. Putting $from back."
    status rolling_back "" ""
    if git_app checkout -q --detach "$previous" && bash "$app_dir/scripts/install.sh" </dev/null; then
        say "Keevah $from is back."
        status done rolled_back "The installer failed, so Keevah $from was put back. See the log."
        return 0
    fi
    fail "The installer failed, and putting $from back failed too. Run the installer by hand: sudo bash $app_dir/scripts/install.sh"
}

main "$@"
exit
