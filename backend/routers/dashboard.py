import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.dependencies import (
    ACCESS_COOKIE,
    ADMIN_ROLES,
    ALL_ROLES,
    SUPER_ADMIN_ONLY,
    get_current_user,
    get_db,
    require_page_role,
    require_role,
    user_from_token,
)
from backend.models import Disposition, Tenant, User, UserRole
from backend.routers.call_logs import call_log_filters
from backend.routers.tenants import get_tenant_in_scope
from backend.services.call_service import CallLogFilters, compute_metrics, list_call_logs
from backend.services.live_calls import LiveCallRegistry, registry
from backend.web import templates

router = APIRouter()

PAGE_SIZE = 25


def _scope(user: User) -> int | None:
    return None if user.role == UserRole.super_admin else user.tenant_id


def _tenant_names(db: Session, user: User) -> dict[int, str]:
    query = select(Tenant.id, Tenant.name)
    if user.role != UserRole.super_admin:
        query = query.where(Tenant.id == user.tenant_id)
    return dict(db.execute(query).all())


def _page(request: Request, name: str, user: User, db: Session, active: str, **context) -> HTMLResponse:
    names = _tenant_names(db, user)
    return templates.TemplateResponse(request, name, {
        "user": user,
        "active_page": active,
        "is_admin": user.role.value in ADMIN_ROLES,
        "is_super": user.role == UserRole.super_admin,
        "tenant_names": names,
        "org_name": "All organisations" if user.role == UserRole.super_admin else names.get(user.tenant_id, ""),
        **context,
    })


# ---------------------------------------------------------------- pages

@router.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard_page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_page_role(ALL_ROLES))):
    active = registry.active(_scope(user))
    recent, _ = list_call_logs(db, user, CallLogFilters(), page=1, page_size=20)
    return _page(request, "dashboard.html", user, db, "dashboard",
                 metrics=compute_metrics(db, user, len(active)), active_calls=active, recent_calls=recent)


@router.get("/call-logs", response_class=HTMLResponse, include_in_schema=False)
def call_logs_page(
    request: Request,
    filters: CallLogFilters = Depends(call_log_filters),
    page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_page_role(ALL_ROLES)),
):
    items, total = list_call_logs(db, user, filters, page, PAGE_SIZE)
    params = {k: v for k, v in request.query_params.items() if k != "page" and v}
    return _page(request, "call_logs.html", user, db, "call_logs",
                 logs=items, total=total, page=page, page_size=PAGE_SIZE, filters=filters,
                 query_params=params, dispositions=[d.value for d in Disposition])


@router.get("/users", response_class=HTMLResponse, include_in_schema=False)
def users_page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_page_role(ADMIN_ROLES))):
    query = select(User).order_by(User.email)
    if user.role != UserRole.super_admin:
        query = query.where(User.tenant_id == user.tenant_id)
    return _page(request, "users.html", user, db, "users", users=db.scalars(query).all())


@router.get("/settings", response_class=HTMLResponse, include_in_schema=False)
def settings_page(
    request: Request, tenant_id: int | None = None,
    db: Session = Depends(get_db), user: User = Depends(require_page_role(ADMIN_ROLES)),
):
    if user.role == UserRole.super_admin and tenant_id is None:
        return RedirectResponse("/tenants", status_code=303)
    tenant = get_tenant_in_scope(db, user, tenant_id if user.role == UserRole.super_admin else user.tenant_id)
    return _page(request, "settings.html", user, db, "settings", tenant=tenant)


@router.get("/tenants", response_class=HTMLResponse, include_in_schema=False)
def tenants_page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_page_role(SUPER_ADMIN_ONLY))):
    return _page(request, "tenants.html", user, db, "tenants", tenants=db.scalars(select(Tenant).order_by(Tenant.name)).all())


# ---------------------------------------------------------------- data

@router.get("/api/metrics")
def metrics(
    tenant_id: int | None = None,
    db: Session = Depends(get_db), user: User = Depends(require_role(ALL_ROLES)),
):
    scope = _scope(user) if user.role != UserRole.super_admin else tenant_id
    return compute_metrics(db, user, len(registry.active(scope)), tenant_id=tenant_id)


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
