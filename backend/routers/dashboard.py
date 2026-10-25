import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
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
from backend.models import Tenant, User, UserRole
from backend.services import local_time
from backend.services.board import Board, BoardRow, build_board
from backend.services.call_service import compute_metrics
from backend.services.dashboard_stats import (
    PeriodError,
    Stats,
    build_stats,
    parse_period,
)
from backend.services.dashboard_status import (
    StatusPanel,
    organisation_status,
    platform_status,
)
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


class DashboardOut(BaseModel):
    stats: Stats
    board: list[BoardRow]  # the organisations in view: open or closed, local time, last call, problems
    live_calls: int
    server_status_visible: bool


@router.get("/api/dashboard", response_model=DashboardOut)
def dashboard(
    range_: str | None = Query(None, alias="range"),
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    tenant_id: int | None = None,
    db: Session = Depends(get_db), user: User = Depends(require_role(ALL_ROLES)),
):
    """The super admin's group (or one organisation with tenant_id); everyone else their own, whatever they ask."""
    if user.role == UserRole.super_admin:
        if tenant_id is None:
            tenants = list(db.scalars(select(Tenant).order_by(Tenant.name)))
        else:
            one = db.get(Tenant, tenant_id)
            if one is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Organisation not found")
            tenants = [one]
        visible = True
    else:
        tenants = [user.tenant]
        visible = user.tenant.show_server_status
    latest_today = max((local_time.today(local_time.zone(t.time_zone)) for t in tenants),
                       default=local_time.today(local_time.user_zone(user)))
    try:
        period = parse_period(range_, date_from, date_to, latest_today)
    except PeriodError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            [{"loc": ["query", e.field], "msg": e.message, "type": "value_error"}]) from None
    ids = {t.id for t in tenants}
    rows = [r for r in build_board(db, user).organisations if r.id in ids]
    live = len(registry.active(None if user.role == UserRole.super_admin and tenant_id is None else tenants[0].id))
    # Read the dates on the organisations' own clock when they share one (always so for one organisation);
    # a group spread over several zones reads on the viewer's.
    zones = {t.time_zone for t in tenants}
    viewer_zone = local_time.zone(zones.pop()) if len(zones) == 1 else local_time.user_zone(user)
    return DashboardOut(stats=build_stats(db, tenants, period, viewer_zone), board=rows,
                        live_calls=live, server_status_visible=visible)


@router.get("/api/dashboard/status", response_model=StatusPanel)
async def dashboard_server_status(db: Session = Depends(get_db), user: User = Depends(require_role(ALL_ROLES))):
    """The whole platform for the super admin; an organisation's own view when its switch is on."""
    if user.role == UserRole.super_admin:
        return await platform_status(db)
    if not user.tenant.show_server_status:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Server status isn't shown for your organisation")
    return await organisation_status(db, user.tenant)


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
