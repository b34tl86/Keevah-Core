import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from limits import parse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.types import ASGIApp, Receive, Scope, Send

LOGIN_LIMIT = "5/minute"
REFRESH_LIMIT = "10/minute"
CODE_LIMIT = "10/minute"  # entering a two-step or emailed code; the codes also have their own attempt caps
RESET_REQUEST_LIMIT = "3/minute"  # asking for a password-reset email
DEFAULT_LIMIT = "200/minute"
LIMITED_PREFIXES = ("/api/", "/auth/")
LIMIT_EXCEEDED = "Rate limit exceeded. Try again later."

# Per-route limits (sign-in, refresh, connection tests) come from @limiter.limit decorators.
limiter = Limiter(key_func=get_remote_address)
_default = parse(DEFAULT_LIMIT)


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
        if limiter.limiter.hit(_default, "default", client):
            return await self.app(scope, receive, send)
        reset_at, _remaining = limiter.limiter.get_window_stats(_default, "default", client)
        retry_after = max(1, int(reset_at - time.time()) + 1)
        response = JSONResponse({"detail": LIMIT_EXCEEDED}, status_code=429, headers={"Retry-After": str(retry_after)})
        await response(scope, receive, send)


def attach_to_app(app: FastAPI) -> None:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
    app.add_middleware(DefaultRateLimitMiddleware)
