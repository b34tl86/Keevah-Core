"""Make a backup now, from the command line, exactly as the nightly job does: BACKUP_DIR, BACKUP_AGE_RECIPIENT and
BACKUP_KEEP come from .env. The result shows on the System page (and a failure is audited) as for any run.

Usage (from the project root; the backend may keep running):  python -m scripts.backup_now
Exit status: 0 saved, 1 failed (or another backup was running), 2 backups aren't set up.
"""
import sys


def main() -> int:
    from backend.database import SessionLocal, utcnow
    from backend.services.backup import runner

    if not runner.configured():
        print(f"Backups aren't set up: {runner.NOT_SET_UP_DETAIL}", file=sys.stderr)
        return 2
    result = runner.run_backup(SessionLocal, runner.folder_target(), utcnow(), trigger="command line")
    if result is None:
        print("Another backup is running in this process; try again when it has finished.", file=sys.stderr)
        return 1
    print(("Saved · " if result.ok else "Failed · ") + result.detail, file=sys.stdout if result.ok else sys.stderr)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
