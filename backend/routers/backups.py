"""Super-admin only: backups. Status and "Back up now" (System health), the settings (Settings → Backups), the list
of backups, and restoring one from the dashboard."""
import secrets
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from limits import parse
from pydantic import BaseModel, StringConstraints, model_validator
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from backend.database import SessionLocal, utcnow
from backend.dependencies import get_db, platform_operator
from backend.middleware.rate_limit import LIMIT_EXCEEDED, limiter
from backend.models import BackupRecord, User
from backend.schemas.common import STRICT_INPUT
from backend.services import account_service, audit_service
from backend.services.backup import BackupError, archive, options, restore
from backend.services.backup import runner as backups
from backend.services.backup.targets import (
    FolderTarget,
    LocationUnreachable,
    archive_org,
    archive_time,
    describe,
    is_archive_name,
)
from backend.services.errors import field_error

router = APIRouter(prefix="/api/system/backups", tags=["backups"])
SUPER = platform_operator
EXTERNAL_CHECK_LIMIT = "10/minute"  # reaches a share or a bucket
BACKUP_RUN_LIMIT = "1/10 minutes"  # for everyone together: each run copies the whole database
_BACKUP_RUN = parse(BACKUP_RUN_LIMIT)
CHECK_LIMIT = "10/hour"  # each try decrypts a whole backup


def _test(location: dict) -> dict:
    """Reach the location, write and remove a probe file, and compare its free space with what a backup needs."""
    try:
        target = options.target_for(location)
        free = target.probe()
    except BackupError as exc:
        return {"ok": False, "detail": str(exc), "free_bytes": None, "needed_bytes": None,
                "code": getattr(exc, "code", None), "can_create": getattr(exc, "can_create", False), "warning": None}
    try:
        needed = backups._data_size(archive.Sources.from_settings()) + backups.SPACE_MARGIN
    except BackupError:
        needed = None
    where = describe(target)
    if free is not None and needed is not None and free < needed:
        return {"ok": False, "free_bytes": free, "needed_bytes": needed, "code": "no_room", "can_create": False,
                "warning": None,
                "detail": f"Keevah can write to {where}, but it has {backups._size(free)} free and a backup needs "
                          f"about {backups._size(needed)}."}
    room = f", {backups._size(free)} free" if free is not None else ""
    warning = None
    if isinstance(target, FolderTarget) and target.open_to_others():
        warning = {"code": "open_to_others",
                   "detail": f"The folder is open to other users on the server. Close it to them: "
                             f"chmod 700 {target.root}"}
    return {"ok": True, "free_bytes": free, "needed_bytes": needed, "code": None, "can_create": False,
            "warning": warning, "detail": f"Keevah can reach and write to {where}{room}."}


# ------------------------------------------------------------------ status and "Back up now"


LAST_FIELDS = ("at", "ok", "size_bytes", "detail", "name", "sha256", "trigger", "scope", "organisation",
               "destination", "label", "keep", "by")


def _last(last: dict | None) -> dict | None:
    if last is None:
        return None
    out = {k: last.get(k) for k in LAST_FIELDS}
    waiting = last.get("download")
    # A backup made for download, while it's still there to download.
    out["download"] = waiting if isinstance(waiting, dict) and backups.waiting_download(waiting.get("name") or "") \
        else None
    return out


@router.get("")
def read_backups(db: Session = Depends(get_db), _user: User = Depends(SUPER)):
    """System health → Backups."""
    backups.remove_expired_downloads()
    saved = options.read(db)
    last = backups.read_status(db)
    copies = 0
    where = None
    if saved.configured:
        try:
            target = backups.current_target(db)
            where = describe(target)
            copies = len(target.list())
        except (OSError, BackupError):
            copies = 0  # e.g. a share that's gone away: the next run reports it
    next_run = backups.next_run_at(db)
    keep = saved.keep
    return {
        "configured": saved.configured,
        "last": _last(last),
        "running": backups.read_progress(db),
        "next_run_at": next_run.isoformat() if next_run else None,
        "keep": keep.count if keep.by == "count" else None,
        "keep_days": keep.days if keep.by == "days" else None,
        "copies": copies,
        "location": where,
        "schedule": saved.schedule.model_dump(),
        "source": saved.source,
        "copy": backups.read_copy(db),
    }


class BackupNow(BaseModel):
    """Back up now's choices. Sent without a body: everything, to the backup location."""
    model_config = STRICT_INPUT

    scope: Literal["everything", "organisation"] = "everything"
    organisation_id: int | None = None
    destination: Literal["location", "download", "both"] = "location"
    label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    keep: bool = False


def _choices(db: Session, body: BackupNow, user: User) -> backups.BackupOptions:
    org = None
    if body.scope == "organisation":
        if body.organisation_id is None:
            raise field_error("organisation_id", "Choose the organisation to back up.")
        org = backups.organisation_of(db, body.organisation_id)
        if org is None:
            raise field_error("organisation_id", "That organisation doesn't exist any more. Choose another.")
    if body.keep and body.destination == "download":
        raise field_error("keep", "Only a backup saved to the backup location can be kept.")
    label = body.label or None
    if label and any(ord(c) < 32 for c in label):
        raise field_error("label", "Use a label on one line, without special characters.")
    return backups.BackupOptions(organisation=org, destination=body.destination, label=label, keep=body.keep,
                                 user_id=user.id, user_name=user.full_name or user.email)


def _wait_seconds() -> int | None:
    """Seconds until Back up now may be pressed again (one every 10 minutes); None when it may now."""
    if not limiter.enabled or limiter.limiter.test(_BACKUP_RUN, "backup-run"):
        return None
    reset_at, _ = limiter.limiter.get_window_stats(_BACKUP_RUN, "backup-run")
    return max(1, int(reset_at - time.time()) + 1)


def _room(db: Session, choice: backups.BackupOptions) -> dict:
    """The backup's expected size and each place's free space against what it needs, before it starts."""
    target, warning = None, None
    if choice.to_location:
        try:
            target = backups.current_target(db)
        except BackupError as exc:
            warning = str(exc)
    try:
        estimate, places = backups.room(archive.Sources.from_settings(), target, choice)
    except (BackupError, OSError):  # can't tell (no local database file, a disk that won't say): not checked
        return {"estimated_bytes": None, "places": [], "enough": True, "warning": warning}
    short = next((p for p in places if not p.enough), None)
    return {"estimated_bytes": estimate,
            "places": [{"where": p.where, "free_bytes": p.free, "needed_bytes": p.need, "enough": p.enough}
                       for p in places],
            "enough": short is None, "warning": short.message() if short else warning}


@router.get("/preflight")
def preflight(
    scope: Literal["everything", "organisation"] = "everything", organisation_id: int | None = None,
    destination: Literal["location", "download", "both"] = "location",
    db: Session = Depends(get_db), user: User = Depends(SUPER),
):
    """Before Back up now: whether one may start now, and whether there's room for it."""
    choice = _choices(db, BackupNow(scope=scope, organisation_id=organisation_id, destination=destination), user)
    return {"configured": backups.configured(db), "running": backups.is_running(), "wait_seconds": _wait_seconds(),
            "kept": backups.kept_count(db), "kept_max": backups.KEPT_MAX, **_room(db, choice)}


@router.post("/run", status_code=202)
def run_backup_now(
    request: Request, background: BackgroundTasks, body: BackupNow | None = None,
    db: Session = Depends(get_db), user: User = Depends(SUPER),
):
    """"Back up now": starts a backup once this request is answered; GET /backups shows its progress and how it
    went."""
    choice = _choices(db, body or BackupNow(), user)
    if not backups.configured(db):
        raise HTTPException(409, f"Backups aren't set up: {backups.NOT_SET_UP_DETAIL}")
    if backups.is_running():
        raise HTTPException(409, "A backup is running now.")
    if choice.keep and backups.kept_count(db) >= backups.KEPT_MAX:
        raise HTTPException(409, backups.KEPT_FULL)
    space = _room(db, choice)
    if not space["enough"]:
        raise HTTPException(409, space["warning"])
    # Counted only now, once the request will start a backup: a refusal above never uses up the slot.
    if limiter.enabled and not limiter.limiter.hit(_BACKUP_RUN, "backup-run"):
        reset_at, _ = limiter.limiter.get_window_stats(_BACKUP_RUN, "backup-run")
        raise HTTPException(429, LIMIT_EXCEEDED, headers={"Retry-After": str(max(1, int(reset_at - time.time()) + 1))})
    audit_service.record(db, "backup.run_requested", tenant_id=None, actor=user, actor_role="super_admin",
                         request=request, details=choice.audit_view())
    db.commit()
    background.add_task(backups.requested_backup, user.id, choice)
    return {"started": True}


@router.get("/list")
def list_backups(db: Session = Depends(get_db), _user: User = Depends(SUPER)):
    """The backups in the current location, newest first, and runs that failed."""
    return backups.list_backups(db)


# ------------------------------------------------------------------ downloads, and keeping backups


def _listed(db: Session, name: str) -> tuple[dict, str]:
    """A backup in the current location's list, and where that is (404 when it isn't there)."""
    if not is_archive_name(name):
        raise HTTPException(400, "That isn't the name of a Keevah backup.")
    listing = backups.list_backups(db)
    if listing["error"]:
        raise HTTPException(409, listing["error"])
    item = next((i for i in listing["items"] if i["name"] == name), None)
    if item is None:
        raise HTTPException(404, "That backup isn't in the backup location any more.")
    return item, listing["location"]


@router.get("/archives/{name}/download")
def download_backup(name: str, request: Request, db: Session = Depends(get_db), user: User = Depends(SUPER)):
    """The encrypted backup file, as it is: a backup made for download (removed once it's been sent), or any
    backup in the list. Its sha256 is in the X-Checksum-SHA256 header. The private key is never on the server."""
    if not is_archive_name(name):
        raise HTTPException(400, "That isn't the name of a Keevah backup.")
    cleanup: Path | None = None
    waiting = backups.waiting_download(name)
    if waiting is not None:
        path, cleanup = waiting, waiting
        status = backups.read_status(db) or {}
        held = status.get("download") if isinstance(status.get("download"), dict) else {}
        checksum = held.get("sha256") if held.get("name") == name else None
        source = "download"
    else:
        _item, where = _listed(db, name)
        target = backups.current_target(db)
        try:
            path = target.local_path(name) if hasattr(target, "local_path") else None
            if path is None:
                cleanup = path = backups.downloads_dir() / f"{backups.FETCH_PREFIX}{secrets.token_hex(8)}-{name}"
                target.get(name, path)
        except (BackupError, OSError) as exc:
            if cleanup is not None:
                cleanup.unlink(missing_ok=True)
            reason = str(exc) if isinstance(exc, BackupError) else (exc.strerror or type(exc).__name__)
            raise HTTPException(409, f"Couldn't fetch the backup: {reason}") from None
        record = backups.record_for(db, name, where)
        checksum = record.sha256 if record is not None else None
        source = "location"
    if not checksum:
        checksum = backups.sha256_of(path)
    size = path.stat().st_size
    audit_service.record(db, "backup.downloaded", tenant_id=None, actor=user, actor_role="super_admin",
                         request=request, details={"name": name, "sha256": checksum, "size_bytes": size,
                                                   "from": source})
    db.commit()
    return FileResponse(path, media_type="application/octet-stream", filename=name,
                        headers={"X-Checksum-SHA256": checksum, "Cache-Control": "no-store"},
                        background=BackgroundTask(_remove, cleanup) if cleanup is not None else None)


def _remove(path: Path) -> None:
    path.unlink(missing_ok=True)


@router.put("/archives/{name}/keep")
def keep_backup(name: str, request: Request, db: Session = Depends(get_db), user: User = Depends(SUPER)):
    """Keep a backup: retention leaves it alone until it's unpinned. At most KEPT_MAX at once."""
    item, where = _listed(db, name)
    record = backups.record_for(db, name, where)
    if record is not None and record.kept:
        return {"kept": True}
    if backups.kept_count(db) >= backups.KEPT_MAX:
        raise HTTPException(409, backups.KEPT_FULL)
    if record is None:
        record = BackupRecord(name=name, location=where, trigger=item.get("trigger") or "nightly",
                              size_bytes=item.get("size_bytes"),
                              scope="organisation" if archive_org(name) else "everything")
        if (made := archive_time(name)) is not None:
            record.created_at = made
        db.add(record)
    record.kept, record.kept_at, record.kept_by_id = True, utcnow(), user.id
    audit_service.record(db, "backup.kept", tenant_id=None, actor=user, actor_role="super_admin", request=request,
                         details={"name": name, "label": record.label})
    db.commit()
    return {"kept": True}


@router.delete("/archives/{name}/keep")
def unpin_backup(name: str, request: Request, db: Session = Depends(get_db), user: User = Depends(SUPER)):
    """Unpin a kept backup: retention applies to it again from the next backup."""
    if not is_archive_name(name):
        raise HTTPException(400, "That isn't the name of a Keevah backup.")
    target = backups.current_target(db)
    record = backups.record_for(db, name, describe(target)) if target is not None else None
    if record is None or not record.kept:
        return {"kept": False}
    record.kept, record.kept_at, record.kept_by_id = False, None, None
    audit_service.record(db, "backup.unpinned", tenant_id=None, actor=user, actor_role="super_admin",
                         request=request, details={"name": name, "label": record.label})
    db.commit()
    return {"kept": False}


# ------------------------------------------------------------------ settings


@router.get("/settings", response_model=options.BackupSettings)
def read_settings(db: Session = Depends(get_db), _user: User = Depends(SUPER)):
    return options.read(db)


@router.put("/settings")
def update_settings(
    body: options.BackupSettingsUpdate, request: Request,
    db: Session = Depends(get_db), user: User = Depends(SUPER),
):
    """Saved only once the location passes Test connection (run again here when the location changed). A new
    location never removes the old backups; `moved_from` says how many could be copied over."""
    current = options.raw(db)
    location = options.stored_location(body.location, current.get("location"))
    changed = not options.same_place(current.get("location"), location) or \
        any(location.get(k) != (current.get("location") or {}).get(k) for k in location if k.endswith("_enc"))
    if changed:
        result = _test(location)
        if not result["ok"]:
            raise field_error("location", f"Test connection failed: {result['detail']}")
    previous = options.save(db, body, location, user)
    after = options.raw(db)
    audit_service.record(db, "backup.settings_changed", tenant_id=None, actor=user, actor_role="super_admin",
                         request=request,
                         details={"before": options.audit_view(previous), "after": options.audit_view(after)})
    db.commit()
    backups.apply_schedule(db)
    moved_from = None
    if previous.get("location") and not options.same_place(previous.get("location"), location):
        try:
            old = options.target_for(previous["location"])
            moved_from = {"location": describe(old), "copies": len(old.list())}
        except (BackupError, OSError):
            moved_from = {"location": None, "copies": 0}
    return {"settings": options.read(db), "moved_from": moved_from}


@router.post("/test-location")
@limiter.limit(EXTERNAL_CHECK_LIMIT)
def test_location(
    request: Request, body: options.LocationTest,
    db: Session = Depends(get_db), user: User = Depends(SUPER),
):
    """Test connection: reach the location, write and remove a probe file, check its free space. A password left
    out uses the saved one."""
    location = options.stored_location(body.location, options.raw(db).get("location"))
    result = _test(location)
    audit_service.record(db, "backup.location_tested", tenant_id=None, actor=user, actor_role="super_admin",
                         request=request,
                         outcome="success" if result["ok"] else "failure",
                         details={"location": options.public_location(location), "detail": result["detail"]})
    db.commit()
    return result


class FolderCreate(BaseModel):
    model_config = STRICT_INPUT

    location: options.FolderLocationIn


@router.post("/create-folder")
@limiter.limit(EXTERNAL_CHECK_LIMIT)
def create_folder(
    request: Request, body: FolderCreate,
    db: Session = Depends(get_db), user: User = Depends(SUPER),
):
    """Create folder, after a Test connection that offered it: makes the missing backup folder (only its last
    part, mode 700, owned by the user Keevah runs as). Refused where a NAS should be mounted, where the folder it
    would be in is missing or closed to Keevah, and for a path with .. in it. The dashboard then tests again."""
    path = body.location.path
    try:
        created = FolderTarget(Path(path)).create()
    except LocationUnreachable as exc:
        raise HTTPException(409, str(exc)) from None
    if created:
        audit_service.record(db, "backup.folder_created", tenant_id=None, actor=user, actor_role="super_admin",
                             request=request, details={"path": path})
        db.commit()
    return {"created": created, "path": path}


@router.post("/copy", status_code=202)
def copy_to_new_location(
    request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(SUPER),
):
    """Copy the backups in the previous location to the current one (nothing is deleted)."""
    if not options.raw(db).get("previous_location"):
        raise HTTPException(409, "There's no earlier location to copy from.")
    if backups.is_copying():
        raise HTTPException(409, "Backups are being copied now.")
    audit_service.record(db, "backup.copy_requested", tenant_id=None, actor=user, actor_role="super_admin",
                         request=request)
    db.commit()
    background.add_task(backups.copy_previous, SessionLocal, user.id)
    return {"started": True}


# ------------------------------------------------------------------ restore


class UploadStart(BaseModel):
    model_config = STRICT_INPUT

    size: int


class RestoreCheck(BaseModel):
    model_config = STRICT_INPUT

    upload_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")] | None = None
    backup: Annotated[str, StringConstraints(max_length=80)] | None = None
    key: Annotated[str, StringConstraints(max_length=4096)]

    @model_validator(mode="after")
    def _one_source(self) -> "RestoreCheck":
        if (self.upload_id is None) == (self.backup is None):
            raise ValueError("Give either an upload or a backup from the list.")
        return self


class RestoreRequest(BaseModel):
    model_config = STRICT_INPUT

    current_password: Annotated[str, StringConstraints(max_length=256)]


def _refused(exc: BackupError, status: int = 409) -> HTTPException:
    return HTTPException(status, str(exc))


@router.get("/restore")
def restore_state(_user: User = Depends(SUPER)):
    return {"helper": restore.helper(), "staged": restore.staged_summary(), "pending": restore.pending(),
            "last": restore.read_status(), "max_upload_bytes": restore.MAX_UPLOAD_BYTES,
            "chunk_bytes": restore.MAX_CHUNK_BYTES}


@router.post("/restore/uploads", status_code=201)
def start_upload(body: UploadStart, _user: User = Depends(SUPER)):
    try:
        return {"id": restore.start_upload(body.size)}
    except BackupError as exc:
        raise _refused(exc, 422) from None


@router.put("/restore/uploads/{upload_id}")
async def upload_chunk(upload_id: str, request: Request, offset: int = Query(ge=0), _user: User = Depends(SUPER)):
    """One chunk of the upload, at `offset`: where the file ends now. Raw bytes (application/octet-stream)."""
    data = bytearray()
    async for piece in request.stream():
        data.extend(piece)
        if len(data) > restore.MAX_CHUNK_BYTES:
            raise HTTPException(413, "Send the file in smaller parts.")
    try:
        received = await run_in_threadpool(restore.add_chunk, upload_id, offset, bytes(data))
    except BackupError as exc:
        raise _refused(exc) from None
    return {"received": received}


@router.post("/restore/check")
@limiter.limit(CHECK_LIMIT)
def check_backup(request: Request, body: RestoreCheck, db: Session = Depends(get_db), user: User = Depends(SUPER)):
    """Decrypt with the private key (used now, never stored), check every file and get it ready for this server."""
    if restore.pending():
        raise HTTPException(409, "A restore is already under way.")
    try:
        found = restore.verify(db, upload_id=body.upload_id, backup_name=body.backup, key_text=body.key)
    except BackupError as exc:
        audit_service.record(db, "backup.restore_checked", tenant_id=None, actor=user, actor_role="super_admin",
                             request=request,
                             outcome="failure", details={"detail": str(exc), "backup": body.backup})
        db.commit()
        raise field_error("key", str(exc)) from None
    audit_service.record(db, "backup.restore_checked", tenant_id=None, actor=user, actor_role="super_admin",
                         request=request,
                         details={"backup": body.backup or "uploaded", "created_at": found["created_at"],
                                  "same_server": found["same_server"]})
    db.commit()
    return found


@router.post("/restore", status_code=202)
def request_restore(
    body: RestoreRequest, request: Request,
    db: Session = Depends(get_db), user: User = Depends(SUPER),
):
    """Hand the checked backup to the restore helper, which stops Keevah, swaps the files in and starts it again."""
    account_service.require_current_password(db, request, user, body.current_password, "backup.restore_refused")
    if restore.pending():
        raise HTTPException(409, "A restore is already under way.")
    summary = restore.staged_summary()
    if summary is None:
        raise HTTPException(409, "Check a backup first.")
    audit_service.record(db, "backup.restore_requested", tenant_id=None, actor=user, actor_role="super_admin",
                         request=request,
                         details={"created_at": summary["created_at"], "same_server": summary["same_server"]})
    db.commit()
    try:
        run_id = restore.request(user.id, utcnow())
    except BackupError as exc:
        raise _refused(exc) from None
    return {"id": run_id}


@router.delete("/restore", status_code=204)
def discard_restore(_user: User = Depends(SUPER)):
    if restore.pending():
        raise HTTPException(409, "A restore is already under way.")
    restore.discard()
