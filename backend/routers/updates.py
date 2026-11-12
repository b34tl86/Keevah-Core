"""System health → Updates and Settings → Version (super admins only): see newer releases, install the newest now or
at a chosen time, and roll back to an earlier version."""
import secrets
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.database import utcnow
from backend.dependencies import get_db, platform_operator
from backend.middleware.rate_limit import limiter
from backend.models import BackupRecord, User
from backend.services import account_service, audit_service, rollback, updates
from backend.services.backup import BackupError, archive, options
from backend.services.backup.targets import LocationFull, describe
from backend.services.errors import field_error
from backend.services.live_calls import registry

router = APIRouter(prefix="/api/system/updates", tags=["updates"])
CHECK_LIMIT = "10/minute"
NOT_AVAILABLE = "Updates aren't set up on this installation. Update it by hand: see the README."
_RUN_KEYS = ("id", "action", "from", "to", "step", "outcome", "detail", "started_at", "finished_at")


class TokenUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Annotated[str, StringConstraints(strip_whitespace=True, pattern=updates.TOKEN_RE.pattern)]


class UpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(max_length=256)
    # When to start (UTC); none starts now.
    at: datetime | None = None
    # Back up first (#31): to the backup location, a one-off backup to download (Update now only), or none (with
    # confirm_no_backup). Left out: the backup location when backups are set up.
    backup: Literal["location", "download", "none"] | None = None
    also_download: bool = False
    # For "download" when no age key is saved: the public key to encrypt the one-off backup to.
    age_recipient: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    confirm_no_backup: bool = False


def _backup_choice(db: Session, body: UpdateRequest, scheduled: bool) -> dict:
    """The backup choice to store with the update, or a 422 on the field to fix."""
    configured = updates.backups.configured(db)
    mode = body.backup or ("location" if configured else None)
    if mode is None:
        raise field_error("backup", "Choose whether to back up first.", 422)
    if body.also_download and (mode != "location" or scheduled):
        raise field_error("also_download", "A copy to download can be made only with Update now, beside a backup to "
                                           "the backup location.", 422)
    if mode == "location":
        if not configured:
            raise field_error("backup", updates.NOT_SET_UP, 422)
        return {"mode": "location", "also_download": body.also_download}
    if mode == "download":
        if scheduled:
            raise field_error("backup", "A backup to download can't be scheduled: nobody would be there to download "
                                        "it. Set up backups, or update now.", 422)
        saved = options.raw(db).get("age_recipient") or ""
        recipient = body.age_recipient or ""
        if recipient:
            try:
                archive.recipient(recipient)
            except BackupError:
                raise field_error("age_recipient", "That isn't an age public key (one starts with age1).",
                                  422) from None
        elif not saved:
            raise field_error("age_recipient", "Paste the public key to encrypt the backup to (it starts with age1).",
                              422)
        return {"mode": "download", "recipient": recipient or None}
    if not body.confirm_no_backup:
        raise field_error("confirm_no_backup", "Tick this to update without a backup.", 422)
    # Booked while backups weren't set up: one is taken after all if they're set up by the time it runs.
    return {"mode": "none", "if_set_up": scheduled and not configured}


def _name(db: Session, user_id) -> str | None:
    user = db.get(User, user_id) if isinstance(user_id, int) else None
    return (user.full_name or user.email) if user else None


def _choice_view(choice: dict | None) -> dict | None:
    """The backup choice, without the public key it carries."""
    if not choice:
        return None
    return {"mode": choice.get("mode"), "also_download": bool(choice.get("also_download")),
            "if_set_up": bool(choice.get("if_set_up"))}


def _view(db: Session) -> dict:
    state = updates.read_state(db)
    check = state.get("check")
    latest = updates.latest_offered(state)
    scheduled, preparing, run = state.get("scheduled"), state.get("preparing"), updates.read_run()
    return {
        "available": updates.available(),
        "installed": updates.installed_version(),
        "check": None if check is None else {key: check.get(key) for key in ("at", "ok", "error", "last_ok_at")},
        "latest": latest,
        "notes": (check or {}).get("notes", []) if latest else [],
        "scheduled": None if not scheduled else {"at": scheduled["at"], "version": scheduled["tag"].removeprefix("v"),
                                                 "by": _name(db, scheduled.get("by")),
                                                 "backup": _choice_view(scheduled.get("backup"))},
        "preparing": None if not preparing else {"version": preparing["tag"].removeprefix("v"),
                                                 "step": preparing.get("step"), "error": preparing.get("error"),
                                                 "at": preparing.get("at"), "action": preparing.get("action", "update"),
                                                 "backup": _choice_view(preparing.get("backup"))},
        # The backup taken before the last update (its label, where it is, and a copy waiting to be downloaded).
        "backup_for": state.get("backup_for"),
        "run": None if not run else {key: run.get(key) for key in _RUN_KEYS},
        "log": updates.log_tail() if run else [],
        "live_calls": len(registry.active(None)),
        # Whether a backup is taken before installing (the confirm dialog says so when it isn't).
        "backups": updates.backups.configured(db),
        # For a private repository: whether a GitHub token is saved, and its last four characters.
        "github_token": updates.token_state(db),
    }


@router.get("")
def read_updates(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    return _view(db)


@router.post("/check")
@limiter.limit(CHECK_LIMIT)
def check_now(request: Request, db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    if not updates.available():
        raise HTTPException(409, NOT_AVAILABLE)
    updates.check(db)
    return _view(db)


@router.post("", status_code=202)
def update(
    body: UpdateRequest, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    """Now, or at `at`. A new request replaces a pending schedule; one already under way can't be replaced."""
    if not updates.available():
        raise HTTPException(409, NOT_AVAILABLE)
    state = updates.read_state(db)
    if updates.busy(state):
        raise HTTPException(409, "An update is already under way.")
    latest = updates.latest_offered(state)
    if latest is None:
        raise HTTPException(409, "Keevah is up to date.")
    now = utcnow()
    at = None
    if body.at is not None:
        at = body.at.astimezone(UTC).replace(tzinfo=None) if body.at.tzinfo else body.at
        if at < now + updates.MIN_AHEAD:
            raise field_error("at", "Choose a time at least a minute from now.", 422)
        if at > now + updates.MAX_AHEAD:
            raise field_error("at", "Choose a time within the next 30 days.", 422)
    choice = _backup_choice(db, body, scheduled=at is not None)
    account_service.require_current_password(db, request, user, body.current_password, "system.update_refused")

    tag = f"v{latest}"
    if choice["mode"] == "none":
        audit_service.record(db, "system.update_backup_skipped", actor=user, actor_role="super_admin",
                             request=request, tenant_id=None,
                             details={**updates._versions(tag), "backups_set_up": updates.backups.configured(db),
                                      "scheduled": at is not None})
    if at is not None:
        updates.schedule(db, user, tag, at, now=now, backup=choice)
    else:
        updates.start(db, user, tag, now=now, backup=choice)
        # The same database as this request (the tests use their own).
        factory = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)
        background.add_task(updates.prepare, factory, tag, user.id, now)
    return _view(db)


@router.get("/backup-plan")
@limiter.limit(CHECK_LIMIT)
def backup_plan(request: Request, db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    """For Back up first in the update dialog: where the backup goes (its name, never its credentials) and the free
    space there, whether an age key is saved (for a one-off download), and when the last full backup was."""
    backups = updates.backups
    configured = backups.configured(db)
    status = backups.read_status(db) or {}
    plan = {"configured": configured, "location": None, "free_bytes": None, "needed_bytes": None, "enough": True,
            "warning": None, "last_backup_at": status.get("last_success_at"),
            "has_key": bool(options.raw(db).get("age_recipient")),
            "kept": backups.kept_count(db), "kept_max": backups.KEPT_MAX}
    if not configured and not plan["has_key"]:
        return plan
    try:
        target = backups.current_target(db) if configured else None
        plan["location"] = describe(target) if target is not None else None
        choice = backups.BackupOptions(destination="location" if configured else "download")
        _, places = backups.room(archive.Sources.from_settings(), target, choice)
    except (BackupError, OSError) as exc:
        plan["warning"] = str(exc) if isinstance(exc, BackupError) else (exc.strerror or type(exc).__name__)
        return plan
    there = next((p for p in places if p.error is LocationFull), None)
    if there is not None:
        plan["free_bytes"], plan["needed_bytes"] = there.free, there.need
    short = next((p for p in places if not p.enough), None)
    if short is not None:
        plan["enough"], plan["warning"] = False, short.message()
    return plan


@router.post("/continue")
def continue_after_download(db: Session = Depends(get_db), user: User = Depends(platform_operator)):
    """The backup was downloaded: go on with the update."""
    try:
        updates.continue_update(db, user, utcnow())
    except updates.UpdateError as exc:
        raise HTTPException(409, str(exc)) from None
    return _view(db)


@router.delete("/preparing")
def cancel_preparing(db: Session = Depends(get_db), user: User = Depends(platform_operator)):
    """Cancel an update waiting for its backup to be downloaded (the backup stays), or dismiss one that stopped."""
    updates.cancel_preparing(db, user)
    return _view(db)


# ------------------------------------------------------------------ Settings → Version: rolling back (#19)

ROLLBACK_LIMIT = "10/hour"  # restoring decrypts a whole backup
NO_UPDATER = ("This installation is updated by installing a new package, so roll back by installing the previous "
              "release's package.")


class RollbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Annotated[str, StringConstraints(max_length=20)]
    # "keep": the code only, today's data stays. "restore": also restore the backup taken before the update.
    data: Literal["keep", "restore"]
    # For "restore": the backup's private key, used once to open and check it, never stored.
    key: Annotated[str, StringConstraints(max_length=4096)] | None = None
    current_password: str = Field(max_length=256)


class AutoRollback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def _versions_view(db: Session) -> dict:
    from backend.services.backup import restore
    from backend.services.backup.targets import archive_time

    installed = updates.installed_version()
    state = updates.read_state(db)
    view = {"available": updates.available(), "installed": installed, "installed_at": None, "targets": [],
            "auto_rollback": bool(state.get(updates.AUTO_ROLLBACK_KEY)),
            "restore_helper": restore.helper() == "linux", "releases_url": rollback.RELEASES_URL}
    if not view["available"]:
        return view
    installs = rollback.history()
    view["installed_at"] = rollback.installed_at(installs, installed)
    for target in rollback.targets(installs, installed):
        name = target["backup"]
        taken = archive_time(name) if name else None
        record = db.scalar(select(BackupRecord).where(BackupRecord.name == name).limit(1)) if name else None
        view["targets"].append({
            "version": target["version"], "installed_at": target["installed_at"], "by": _name(db, target["by"]),
            "compatible": target["reason"] is None, "reason": target["reason"],
            "backup": None if not name else {"name": name, "label": record.label if record else None,
                                             "at": taken.isoformat() if taken else None},
            "calls_since": rollback.calls_since(db, taken) if taken else None,
        })
    return view


@router.get("/versions")
def read_versions(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    """Settings → Version: what's installed, and the earlier versions Keevah can go back to."""
    return _versions_view(db)


@router.post("/rollback", status_code=202)
@limiter.limit(ROLLBACK_LIMIT)
def roll_back(
    body: RollbackRequest, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    """Back to an earlier version: the code only, or with the backup taken before the update restored."""
    from backend.services.backup import restore

    if not updates.available():
        raise HTTPException(409, NO_UPDATER)
    if updates.busy(updates.read_state(db)):
        raise HTTPException(409, "An update or a rollback is already under way.")
    installed = updates.installed_version()
    target = rollback.allowed(rollback.history(), installed, body.version)
    if target is None:
        raise field_error("version", "Keevah can't go back to that version from here.", 422)
    if body.data == "keep" and target["reason"]:
        raise field_error("data", f"{target['reason']} Restore the backup taken before the update instead.", 422)
    restore_id = None
    if body.data == "restore":
        if not target["backup"]:
            raise field_error("data", "No backup was taken before that update, so there's none to restore.", 422)
        if restore.helper() != "linux":
            raise HTTPException(409, "This server has no restore helper (it wasn't set up with the installer), so "
                                     "the backup can't be restored from here.")
        if not body.key:
            raise field_error("key", "Paste the backup's private key.", 422)
    account_service.require_current_password(db, request, user, body.current_password, "system.rollback_refused")
    if body.data == "restore":
        if restore.pending():
            raise HTTPException(409, "A restore is already under way.")
        try:  # decrypt and check every file now, so a wrong key or a missing backup changes nothing
            restore.verify(db, upload_id=None, backup_name=target["backup"], key_text=body.key)
        except BackupError as exc:
            raise field_error("key", str(exc), 422) from None
        restore_id = secrets.token_hex(8)
    try:
        updates.request_rollback(db, user, body.version, data=body.data, backup=target["backup"],
                                 restore_id=restore_id, now=utcnow())
    except updates.UpdateError as exc:
        raise HTTPException(409, str(exc)) from None
    factory = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)
    background.add_task(updates.tell_later, factory, f"Keevah is rolling back to {body.version}",
                        [f"{user.full_name or user.email} asked to roll Keevah back from {installed} to "
                         f"{body.version}" + (", restoring the backup taken before the update." if restore_id else
                                              ", keeping today's data."),
                         "Keevah restarts: calls that start meanwhile go to the fallback extension. You'll get "
                         "another email when it's back."], "warning")
    return _view(db)


@router.put("/auto-rollback")
def set_auto_rollback(body: AutoRollback, db: Session = Depends(get_db), user: User = Depends(platform_operator)):
    """Roll the code back by itself when an update fails its health check (off until turned on)."""
    updates.set_auto_rollback(db, user, body.enabled)
    return _versions_view(db)


@router.delete("/scheduled", status_code=204)
def cancel_scheduled(db: Session = Depends(get_db), user: User = Depends(platform_operator)):
    """Nothing scheduled is fine too: the outcome is the same."""
    updates.cancel(db, user)
    return Response(status_code=204)


@router.put("/github-token")
@limiter.limit(CHECK_LIMIT)
def save_github_token(
    body: TokenUpdate, request: Request, db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    """Tried with GitHub first: a token GitHub turns away isn't saved. When GitHub can't be reached it is saved as
    entered. Then the releases are checked with it, where the updater is set up."""
    try:
        updates.list_tags(body.token)
        checked = True
    except updates.UpdateError as exc:
        if str(exc) == updates.TOKEN_REFUSED:
            raise field_error("token", "GitHub didn't accept this token, or it can't read the repository. Give it "
                                       "access to Keevah-Core, with Contents: Read-only.", 422) from exc
        checked = False
    updates.save_token(db, body.token, user)
    audit_service.record(db, "system.github_token_updated", actor=user, actor_role="super_admin", request=request,
                         tenant_id=None,
                         details={"last4": body.token[-4:], "checked_with_github": checked})
    db.commit()
    if updates.available():
        updates.check(db)
    return _view(db)


@router.delete("/github-token")
def remove_github_token(request: Request, db: Session = Depends(get_db), user: User = Depends(platform_operator)):
    """Back to checking without one, which works only while the repository is public."""
    if updates.remove_token(db):
        audit_service.record(db, "system.github_token_removed", actor=user, actor_role="super_admin", request=request,
                             tenant_id=None)
        db.commit()
    return _view(db)
