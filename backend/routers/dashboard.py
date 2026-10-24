import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.dependencies import (
    ACCESS_COOKIE,
    ALL_ROLES,
    get_current_user,
    get_db,
    require_role,
    user_from_token,
)
from backend.models import User, UserRole
from backend.services.board import Board, build_board
from backend.services.call_service import compute_metrics
from backend.services.live_calls import LiveCallRegistry, registry

router = APIRouter()


def _scope(user: User) -> int | None:
    return None if user.role == UserRole.super_admin else user.tenant_id


# ---------------------------------------------------------------- data

@router.get("/api/metrics")
def metrics(
    tenant_id: int | None = None,
    db: Session = Depends(get_db), user: User = Depends(require_role(ALL_ROLES)),
):
    scope = _scope(user) if user.role != UserRole.super_admin else tenant_id
    return compute_metrics(db, user, len(registry.active(scope)), tenant_id=tenant_id)


@router.get("/api/board", response_model=Board)
def board(db: Session = Depends(get_db), user: User = Depends(require_role(ALL_ROLES))):
    """Every organisation the caller may see, one row each: status, today's calls, what needs attention."""
    return build_board(db, user)


@router.get("/api/live-calls")
def live_calls(user: User = Depends(require_role(ALL_ROLES))):
    return registry.active(_scope(user))


def format_sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


async def sse_events(
    reg: LiveCallRegistry,
    tenant_id: int | None,
    is_disconnected: Callable[[], Awaitable[bool]],
    keepalive_seconds: float = 15.0,
    still_authorized: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncIterator[str]:
    sub = reg.subscribe(tenant_id)
    try:
        yield format_sse("snapshot", {"calls": reg.active(tenant_id)})
        while not await is_disconnected():
            try:
                event = await asyncio.wait_for(sub.queue.get(), timeout=keepalive_seconds)
            except TimeoutError:
                # Re-check the session on every keepalive: logout, deprovisioning, password reset
                # or token expiry ends the stream; the browser then refreshes and reconnects.
                if still_authorized is not None and not await still_authorized():
                    return
                yield ": keepalive\n\n"
                continue
            yield format_sse(event["type"], event)
    finally:
        reg.unsubscribe(sub)


def session_checker(app, token: str | None) -> Callable[[], Awaitable[bool]]:
    """Async check that `token` is still a valid session, using a short-lived DB session each time."""
    # Resolve get_db the way FastAPI would, so dependency overrides apply here too.
    db_dependency = app.dependency_overrides.get(get_db, get_db)

    def check() -> bool:
        sessions = db_dependency()
        db = next(sessions)
        try:
            user_from_token(db, token)
            return True
        except HTTPException:
            return False
        finally:
            sessions.close()

    async def still_authorized() -> bool:
        return await run_in_threadpool(check)

    return still_authorized


def _stream_user(request: Request, db: Session = Depends(get_db, scope="function")) -> User:
    # Function scope: the DB session closes before the (long-lived) stream starts.
    return get_current_user(request, db)


@router.get("/api/events/calls")
async def call_events(request: Request, user: User = Depends(_stream_user)):
    return StreamingResponse(
        sse_events(registry, _scope(user), request.is_disconnected,
                   still_authorized=session_checker(request.app, request.cookies.get(ACCESS_COOKIE))),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
