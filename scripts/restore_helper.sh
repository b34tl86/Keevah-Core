#!/usr/bin/env bash
# Keevah's restore helper: swaps in the backup a super admin checked in Settings → Backups → Restore, and puts the
# old files back if Keevah doesn't come up on it.
#
# scripts/install.sh copies this file to /usr/local/lib/keevah/keevah-restore, root's own copy, so the keevah user
# can't change what root runs. keevah-restore.path starts keevah-restore.service, which runs it as root, when the
# backend writes request/restore.json:
#
#   UPDATE_DIR/request/restore.json   {"id": "...", "staged": "...", "requested_by": 7, "at": "..."}   the backend
#   UPDATE_DIR/restore-status.json    the restore's step and outcome                                  this script
#   UPDATE_DIR/restore.log            everything it printed                                            this script
#
# Root only stops and starts the services. The files are swapped by scripts/restore_backup.py running as the keevah
# user (who owns them), from the one staging folder the dashboard uses, never a path the request names. The request
# is never read through a link.
set -Eeuo pipefail

# Reads the request without following a link, deletes it, and prints "ID USER_ID" ("-" for a value that isn't valid).
READ_REQUEST_PY='
import json, os, re, stat, sys
path = sys.argv[1]
try:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
except OSError:
    try:
        os.unlink(path)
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
run_id = request.get("id") if isinstance(request, dict) else None
by = request.get("requested_by") if isinstance(request, dict) else None
run_id = run_id if isinstance(run_id, str) and re.fullmatch(r"[0-9a-f]{16}", run_id) else "-"
by = str(by) if isinstance(by, int) and not isinstance(by, bool) else "-"
print(run_id, by)
'

# Writes restore-status.json whole: beside it, then renamed into place. The detail comes from the restore tool's own
# status file when there is one.
WRITE_STATUS_PY='
import json, os, sys, tempfile
from datetime import datetime, timezone
folder, run_id, by, step, outcome, detail, tool_status = sys.argv[1:8]
found = ""
try:  # written by the keevah user: never followed through a link, and only a small plain file
    fd = os.open(tool_status, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        import stat
        if stat.S_ISREG(os.fstat(fd).st_mode):
            found = str(json.loads(os.read(fd, 65536)).get("detail") or "")[:2000]
    finally:
        os.close(fd)
except (OSError, ValueError, AttributeError):
    found = ""
status = {"id": run_id, "requested_by": int(by) if by.isdigit() else None, "step": step,
          "outcome": outcome or None, "detail": " ".join(x for x in (found, detail) if x) or None,
          "at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")}
handle, temp = tempfile.mkstemp(dir=folder, prefix=".restore-status-", suffix=".tmp")
with os.fdopen(handle, "w") as out:
    json.dump(status, out)
os.chmod(temp, 0o644)
os.replace(temp, os.path.join(folder, "restore-status.json"))
'

main() {
    local app_dir=${KEEVAH_APP_DIR:-/opt/keevah}
    local update_dir=${KEEVAH_UPDATE_DIR:-/var/lib/keevah-update}
    local service_user=${KEEVAH_SERVICE_USER-keevah}
    local service_home=${KEEVAH_SERVICE_HOME:-/var/lib/keevah}
    local request=$update_dir/request/restore.json
    local work=$app_dir/data/restore
    local staged=$work/staged journal=$work/journal.json tool_status=$work/apply-status.json
    local run_id by

    [ -e "$request" ] || [ -L "$request" ] || return 0
    exec 9>"$update_dir/.restore-lock"
    flock -n 9 || return 0
    read -r run_id by < <(python3 -I -c "$READ_REQUEST_PY" "$request") || true
    [ -n "${run_id:-}" ] && [ "$run_id" != - ] || return 0
    [ "$by" = - ] && by=""

    : >"$update_dir/restore.log"
    chmod 644 "$update_dir/restore.log"
    exec >>"$update_dir/restore.log" 2>&1

    status() { python3 -I -c "$WRITE_STATUS_PY" "$update_dir" "$run_id" "$by" "$1" "$2" "$3" "$tool_status"; }
    say() { printf '%s %s\n' "$(date -u +%H:%M:%S)" "$*"; }
    as_app() { (cd "$app_dir" && runuser -u "$service_user" -- env HOME="$service_home" "$@"); }
    answering() {
        local i
        for i in $(seq 1 60); do
            if curl -s -o /dev/null --max-time 2 http://127.0.0.1:8000/; then return 0; fi
            sleep 2
        done
        return 1
    }
    trap 'status done failed "The restore helper stopped unexpectedly. See $update_dir/restore.log." || true' ERR

    if [ -L "$work" ] || [ ! -d "$staged" ] || [ -L "$staged" ]; then
        status done failed "The checked backup isn't there any more. Check it again in Settings → Backups."
        return 0
    fi
    rm -f "$tool_status"
    say "Restore $run_id asked for (user ${by:-unknown}). Stopping Keevah."
    status restoring "" ""
    systemctl stop keevah-telephony.service keevah-backend.service || true

    if ! as_app .venv/bin/python -m scripts.restore_backup --staged "$staged" --apply --root "$app_dir" \
            --journal "$journal" --status "$tool_status" --id "$run_id" ${by:+--by "$by"}; then
        say "The restore stopped; the tool put the old files back. Starting Keevah."
        systemctl start keevah-backend.service keevah-telephony.service || true
        status done failed ""
        return 0
    fi

    say "Files swapped in. Starting Keevah."
    systemctl start keevah-backend.service keevah-telephony.service || true
    if answering; then
        rm -f "$journal"
        say "Keevah is answering on the restored data."
        status done succeeded ""
        return 0
    fi

    say "Keevah didn't come up on the restored data. Putting the old files back."
    systemctl stop keevah-telephony.service keevah-backend.service || true
    if as_app .venv/bin/python -m scripts.restore_backup --rollback "$journal"; then
        systemctl start keevah-backend.service keevah-telephony.service || true
        status done rolled_back "Keevah didn't start on the restored backup, so the files it replaced were put back."
    else
        status done failed "Keevah didn't start on the restored backup, and putting the old files back failed. The old files are kept as *.before-restore-*. See $update_dir/restore.log."
    fi
}

main "$@"
