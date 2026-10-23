import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIASGIMiddleware
from slowapi.util import get_remote_address

LOGIN_LIMIT = "5/minute"
REFRESH_LIMIT = "10/minute"
DEFAULT_LIMIT = "200/minute"

limiter = Limiter(key_func=get_remote_address, default_limits=[DEFAULT_LIMIT])


def _retry_after_seconds(request: Request) -> int:
    current = getattr(request.state, "view_rate_limit", None)
    if current is None:
        return 60
    reset_at, _remaining = limiter.limiter.get_window_stats(current[0], *current[1])
    return max(1, int(reset_at - time.time()) + 1)


def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        {"detail": "Rate limit exceeded. Try again later."},
        status_code=429,
        headers={"Retry-After": str(_retry_after_seconds(request))},
    )


def attach_to_app(app: FastAPI) -> None:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
    app.add_middleware(SlowAPIASGIMiddleware)
