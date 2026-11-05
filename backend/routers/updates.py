"""System health → Updates (super admins only): see newer releases, and install the newest now or at a chosen time."""
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session, sessionmaker

from backend.database import utcnow
from backend.dependencies import SUPER_ADMIN_ONLY, get_db, require_role
from backend.middleware.rate_limit import limiter
from backend.models import User
from backend.services import account_service, updates
from backend.services.errors import field_error
from backend.services.live_calls import registry

router = APIRouter(prefix="/api/system/updates", tags=["updates"])
CHECK_LIMIT = "10/minute"
NOT_AVAILABLE = "Updates aren't set up on this installation. Update it by hand: see the README."
_RUN_KEYS = ("id", "from", "to", "step", "outcome", "detail", "started_at", "finished_at")


class UpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(max_length=256)
    # When to start (UTC); none starts now.
    at: datetime | None = None


def _name(db: Session, user_id) -> str | None:
    user = db.get(User, user_id) if isinstance(user_id, int) else None
    return (user.full_name or user.email) if user else None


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
                                                 "by": _name(db, scheduled.get("by"))},
        "preparing": None if not preparing else {"version": preparing["tag"].removeprefix("v"),
                                                 "step": preparing.get("step"), "error": preparing.get("error"),
                                                 "at": preparing.get("at")},
        "run": None if not run else {key: run.get(key) for key in _RUN_KEYS},
        "log": updates.log_tail() if run else [],
        "live_calls": len(registry.active(None)),
        # Whether a backup is taken before installing (the confirm dialog says so when it isn't).
        "backups": updates.backups.configured(),
    }


@router.get("")
def read_updates(db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    return _view(db)


@router.post("/check")
@limiter.limit(CHECK_LIMIT)
def check_now(request: Request, db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    if not updates.available():
        raise HTTPException(409, NOT_AVAILABLE)
    updates.check(db)
    return _view(db)


@router.post("", status_code=202)
def update(
    body: UpdateRequest, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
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
    account_service.require_current_password(db, request, user, body.current_password, "system.update_refused")

    tag = f"v{latest}"
    if at is not None:
        updates.schedule(db, user, tag, at, now=now)
    else:
        updates.start(db, user, tag, now=now)
        # The same database as this request (the tests use their own).
        factory = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)
        background.add_task(updates.prepare, factory, tag, user.id, now)
    return _view(db)


@router.delete("/scheduled", status_code=204)
def cancel_scheduled(db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    """Nothing scheduled is fine too: the outcome is the same."""
    updates.cancel(db, user)
    return Response(status_code=204)
