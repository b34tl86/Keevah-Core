"""Rolling Keevah back to a version installed before (issue #19), on servers set up with scripts/install.sh.

Updates are git tags, so the previous versions are still in the checkout. The root updater (scripts/update.sh)
keeps `UPDATE_DIR/history.json`: each version it installed, when, who asked, and the backup taken first. Only root
writes it, and the updater rolls back only to a version listed there, so the backend can't ask for anything else.

Rolling back is an update in reverse: the backend writes `request/update.json` with `"action": "rollback"`, and the
updater checks the old tag out, runs its installer (which restarts Keevah), and checks Keevah is healthy before
saying it worked. Calls that start while Keevah restarts go to the fallback extension, as in any restart: the
dialplan sends a call there when the telephony service doesn't answer.

Data: Keevah's database changes only add tables and columns, which older versions ignore, so the earlier code
normally runs on today's data ("keep"). A release that changes the database in a way older code can't read is
listed in NO_ROLLBACK_PAST; rolling back past it can only restore the backup taken before the update ("restore"),
which loses the calls and changes made since. Restoring uses the restore helper, with the backup's private key
given in the dialog (used once, never stored), the same way as Settings → Backups → Restore.
"""
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import CallLog
from backend.services import updates
from backend.services.backup.targets import archive_org, is_archive_name

HISTORY_NAME = "history.json"
KEEP_VERSIONS = 2  # how many earlier versions are offered
AUTO_KEY = updates.AUTO_ROLLBACK_KEY
RELEASES_URL = "https://github.com/b34tl86/Keevah-Core/releases"

# Releases whose changes older versions can't run on, with the reason shown. Rolling back from one of these (or a
# later version) to a version before it can only restore the backup taken before the update. Add the release that
# makes such a change here (a column removed or renamed, data moved to a new place, files rewritten).
NO_ROLLBACK_PAST: dict[str, str] = {
    "1.2.0": "Keevah 1.2.0 moved everyone into organisation memberships, which earlier versions don't read.",
}


def history() -> list[dict]:
    """What the updater installed, oldest first: version, at (naive UTC, None when not known), by, how, backup."""
    folder = updates.update_dir()
    found = updates._read_json(folder / HISTORY_NAME) if folder else None
    installs = found.get("installs") if isinstance(found, dict) else None
    out = []
    for item in installs if isinstance(installs, list) else []:
        if not isinstance(item, dict) or updates.parse_version(item.get("version")) is None:
            continue
        backup = item.get("backup")
        whole = isinstance(backup, str) and is_archive_name(backup) and not archive_org(backup)  # restorable
        out.append({"version": item["version"], "at": item.get("at") if isinstance(item.get("at"), str) else None,
                    "by": item.get("by") if isinstance(item.get("by"), int) else None,
                    "how": item.get("how") if isinstance(item.get("how"), str) else None,
                    "backup": backup if whole else None})
    return out


def installed_at(installs: list[dict], version: str) -> str | None:
    """When `version` was last installed."""
    return next((i["at"] for i in reversed(installs) if i["version"] == version), None)


def compatibility(current: str, target: str) -> str | None:
    """Why `target` can't run on today's data, or None when it can."""
    low, high = updates.parse_version(target), updates.parse_version(current)
    for version, reason in NO_ROLLBACK_PAST.items():
        barrier = updates.parse_version(version)
        if low is not None and high is not None and barrier is not None and low < barrier <= high:
            return reason
    return None


def targets(installs: list[dict], current: str) -> list[dict]:
    """The versions Keevah can go back to: the last KEEP_VERSIONS installed before, older than `current`, newest
    first. Each has the backup taken when it was updated away from (the next install's), when there was one."""
    now = updates.parse_version(current)
    seen: set[str] = set()
    out = []
    for index in range(len(installs) - 1, -1, -1):
        item = installs[index]
        version = item["version"]
        if version in seen or now is None or updates.parse_version(version) >= now:
            continue
        seen.add(version)
        after = installs[index + 1] if index + 1 < len(installs) else None
        out.append({"version": version, "installed_at": item["at"], "by": item["by"],
                    "backup": after.get("backup") if after else None, "reason": compatibility(current, version)})
        if len(out) == KEEP_VERSIONS:
            break
    return out


def allowed(installs: list[dict], current: str, version: str) -> dict | None:
    return next((t for t in targets(installs, current) if t["version"] == version), None)


def calls_since(db: Session, since: datetime | None) -> int | None:
    """Calls (not test calls) since then: what restoring a backup taken then would lose."""
    if since is None:
        return None
    return db.scalar(select(func.count()).select_from(CallLog)
                     .where(CallLog.started_at >= since, CallLog.is_test.is_(False))) or 0
