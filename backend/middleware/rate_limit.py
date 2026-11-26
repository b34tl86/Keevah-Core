import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from limits import RateLimitItem, parse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.types import ASGIApp, Receive, Scope, Send

LOGIN_LIMIT = "5/minute"
REFRESH_LIMIT = "10/minute"
CODE_LIMIT = "10/minute"  # entering a two-step or emailed code; the codes also have their own attempt caps
RESET_REQUEST_LIMIT = "3/minute"  # asking for a password-reset email
DEFAULT_LIMIT = "200/minute"
POLL_ADDRESS_LIMIT = "300/minute"  # the Downloads list, per address, in its own bucket (it has a per-person limit too)
OWN_LIMITS: frozenset[tuple[str, str]] = frozenset({("GET", "/api/reports/exports")})
LIMITED_PREFIXES = ("/api/", "/auth/")
LIMIT_EXCEEDED = "Rate limit exceeded. Try again later."

# Per-route limits (sign-in, refresh, connection tests) come from @limiter.limit decorators.
limiter = Limiter(key_func=get_remote_address)
_default = parse(DEFAULT_LIMIT)
_poll_address = parse(POLL_ADDRESS_LIMIT)


def _retry_after_seconds(request: Request) -> int:
    current = getattr(request.state, "view_rate_limit", None)
    if current is None:
        return 60
    reset_at, _remaining = limiter.limiter.get_window_stats(current[0], *current[1])
    return max(1, int(reset_at - time.time()) + 1)


def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        {"detail": LIMIT_EXCEEDED},
        status_code=429,
        headers={"Retry-After": str(_retry_after_seconds(request))},
    )


class DefaultRateLimitMiddleware:
    """DEFAULT_LIMIT per client address across the dashboard API (/api and /auth).

    slowapi's own middleware looks the route up in app.routes, but FastAPI keeps included routers
    as nested objects there, so it never found a route and treated every request as exempt.
    Matching on the path instead doesn't depend on how routes are registered. /internal (the
    telephony service on loopback) and the dashboard's own files are never limited.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not limiter.enabled or not scope["path"].startswith(LIMITED_PREFIXES):
            return await self.app(scope, receive, send)
        client = (scope.get("client") or ("unknown",))[0]
        # Routes with their own per-person limit are counted in a bucket of their own, so polling never uses up the
        # address's shared one. They are still counted per address, before sign-in is checked (a flood of 401s is limited).
        item, bucket = (_poll_address, "poll") if (scope["method"], scope["path"]) in OWN_LIMITS else (_default, "default")
        if limiter.limiter.hit(item, bucket, client):
            return await self.app(scope, receive, send)
        reset_at, _remaining = limiter.limiter.get_window_stats(item, bucket, client)
        retry_after = max(1, int(reset_at - time.time()) + 1)
        response = JSONResponse({"detail": LIMIT_EXCEEDED}, status_code=429, headers={"Retry-After": str(retry_after)})
        await response(scope, receive, send)


def limit_per_user(item: RateLimitItem, name: str, user_id: int) -> None:
    """Counts one hit for this person under `name` and answers 429 once their limit is used up.

    Unlike @limiter.limit this is keyed by person, not by address, so an office behind one address
    does not share a limit. Call it after the checks that should not use a hit up (such as a 404).
    """
    if not limiter.enabled or limiter.limiter.hit(item, name, str(user_id)):
        return
    reset_at, _remaining = limiter.limiter.get_window_stats(item, name, str(user_id))
    raise HTTPException(429, LIMIT_EXCEEDED, headers={"Retry-After": str(max(1, int(reset_at - time.time()) + 1))})


def attach_to_app(app: FastAPI) -> None:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
    app.add_middleware(DefaultRateLimitMiddleware)
