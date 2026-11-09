"""System health → Updates (super admins only): see newer releases, and install the newest now or at a chosen time."""
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session, sessionmaker

from backend.database import utcnow
from backend.dependencies import get_db, platform_operator
from backend.middleware.rate_limit import limiter
from backend.models import User
from backend.services import account_service, audit_service, updates
from backend.services.errors import field_error
from backend.services.live_calls import registry

router = APIRouter(prefix="/api/system/updates", tags=["updates"])
CHECK_LIMIT = "10/minute"
NOT_AVAILABLE = "Updates aren't set up on this installation. Update it by hand: see the README."
_RUN_KEYS = ("id", "from", "to", "step", "outcome", "detail", "started_at", "finished_at")


class TokenUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Annotated[str, StringConstraints(strip_whitespace=True, pattern=updates.TOKEN_RE.pattern)]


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
