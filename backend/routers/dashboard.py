import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import date
from time import monotonic

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.dependencies import (
    ACCESS_COOKIE,
    authenticate_token,
    get_current_user,
    get_db,
    named_tenant_id,
    org_scope,
)
from backend.models import Tenant
from backend.permissions import Cap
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
from backend.services.scope import OrgScope, resolve_scope

router = APIRouter()

DASHBOARD = org_scope(Cap.DASHBOARD_VIEW, allow_platform=True)


# ---------------------------------------------------------------- data

@router.get("/api/metrics")
def metrics(db: Session = Depends(get_db), scope: OrgScope = Depends(DASHBOARD)):
    return compute_metrics(db, scope, len(registry.active(scope.tenant_id, scope.departments)))


@router.get("/api/board", response_model=Board)
def board(db: Session = Depends(get_db), scope: OrgScope = Depends(DASHBOARD)):
    """Every organisation the scope covers, one row each: status, today's calls, what needs attention."""
    return build_board(db, scope)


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
    db: Session = Depends(get_db), scope: OrgScope = Depends(DASHBOARD),
):
    """An operator's group (or one organisation with tenant_id); a member's organisation. A department-limited
    person's numbers come from their departments' calls, and they never see the server status panel."""
    if scope.tenant is None:
        tenants = list(db.scalars(select(Tenant).order_by(Tenant.name)))
    else:
        tenants = [scope.tenant]
    latest_today = max((local_time.today(local_time.zone(t.time_zone)) for t in tenants),
                       default=local_time.today(scope.zone))
    try:
        period = parse_period(range_, date_from, date_to, latest_today)
    except PeriodError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            [{"loc": ["query", e.field], "msg": e.message, "type": "value_error"}]) from None
    ids = {t.id for t in tenants}
    rows = [r for r in build_board(db, scope).organisations if r.id in ids]
    live = len(registry.active(scope.tenant_id, scope.departments))
    # Read the dates on the organisations' own clock when they share one (always so for one organisation);
    # a group spread over several zones reads on the viewer's.
    zones = {t.time_zone for t in tenants}
    viewer_zone = local_time.zone(zones.pop()) if len(zones) == 1 else scope.zone
    return DashboardOut(stats=build_stats(db, tenants, period, viewer_zone, departments=scope.departments),
                        board=rows, live_calls=live, server_status_visible=_server_status_visible(scope))


def _server_status_visible(scope: OrgScope) -> bool:
    """Operators always; members of an organisation that shows it, unless they're department-limited."""
    if scope.is_operator:
        return True
    return scope.departments is None and bool(scope.tenant.show_server_status)


@router.get("/api/dashboard/status", response_model=StatusPanel)
async def dashboard_server_status(db: Session = Depends(get_db), scope: OrgScope = Depends(DASHBOARD)):
    """The whole platform for an operator; an organisation's own view for its members, when it shows one."""
    if scope.is_operator:
        return await platform_status(db)
    if not _server_status_visible(scope):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Server status isn't shown for your organisation")
    return await organisation_status(db, scope.tenant)


@router.get("/api/live-calls")
def live_calls(scope: OrgScope = Depends(DASHBOARD)):
    return registry.active(scope.tenant_id, scope.departments)


def format_sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


async def sse_events(
    reg: LiveCallRegistry,
    tenant_id: int | None,
    is_disconnected: Callable[[], Awaitable[bool]],
    keepalive_seconds: float = 15.0,
    still_authorized: Callable[[], Awaitable[bool]] | None = None,
    *,
    departments: frozenset[str] | None = None,
) -> AsyncIterator[str]:
    sub = reg.subscribe(tenant_id, departments)
    try:
        yield format_sse("snapshot", {"calls": reg.active(tenant_id, departments)})
        last_check = monotonic()
        while not await is_disconnected():
            try:
                event = await asyncio.wait_for(sub.queue.get(), timeout=keepalive_seconds)
            except TimeoutError:
                event = None
            # Re-check access on a clock, after events as well as on the keepalive, so a busy stream is checked
            # too. Sign-out, a switched-off membership, or a changed role or department list ends the stream; the
            # browser then reconnects with whatever the person may see now.
            if still_authorized is not None and monotonic() - last_check >= keepalive_seconds:
                if not await still_authorized():
                    return
                last_check = monotonic()
            yield ": keepalive\n\n" if event is None else format_sse(event["type"], event)
    finally:
        reg.unsubscribe(sub)


# What a stream was opened for: (organisation, departments, may see the dashboard). Any change ends the stream.
StreamKey = tuple[int | None, frozenset[str] | None, bool]


def _stream_key(scope: OrgScope) -> StreamKey:
    return scope.tenant_id, scope.departments, scope.can(Cap.DASHBOARD_VIEW)


def scope_checker(app, token: str | None, requested_tenant_id: int | None,
                  key: StreamKey) -> Callable[[], Awaitable[bool]]:
    """Async check that `token` is still a valid session whose scope is still `key`, with a short-lived DB session
    each time."""
    # Resolve get_db the way FastAPI would, so dependency overrides apply here too.
    db_dependency = app.dependency_overrides.get(get_db, get_db)

    def check() -> bool:
        sessions = db_dependency()
        db = next(sessions)
        try:
            user = authenticate_token(db, token)[0]
            return _stream_key(resolve_scope(db, user, requested_tenant_id, allow_platform=True)) == key
        except HTTPException:
            return False
        finally:
            sessions.close()

    async def still_authorized() -> bool:
        return await run_in_threadpool(check)

    return still_authorized


def _stream_scope(request: Request, db: Session = Depends(get_db, scope="function")) -> StreamKey:
    """The scope when the stream opens, kept as plain values. Function scope: the DB session closes before the
    (long-lived) stream starts."""
    user = get_current_user(request, db)
    scope = resolve_scope(db, user, named_tenant_id(request), allow_platform=True)
    scope.require(Cap.DASHBOARD_VIEW)
    return _stream_key(scope)


@router.get("/api/events/calls")
async def call_events(request: Request, key: StreamKey = Depends(_stream_scope)):
    tenant_id, departments, _ = key
    return StreamingResponse(
        sse_events(registry, tenant_id, request.is_disconnected, departments=departments,
                   still_authorized=scope_checker(request.app, request.cookies.get(ACCESS_COOKIE),
                                                  named_tenant_id(request), key)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
