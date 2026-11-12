import secrets

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# /internal/* is authenticated by a shared-secret header, and /api/v1/* (the public API) by an API token in the
# Authorization header: neither ever reads the cookies, so a forged cross-site request has nothing to ride on.
EXEMPT_PREFIXES = ("/internal/", "/api/v1/")


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_cookie_header(token: str, secure: bool) -> str:
    cookie = f"{CSRF_COOKIE}={token}; Path=/; SameSite=Strict"
    return cookie + "; Secure" if secure else cookie


class CSRFMiddleware:
    """Double-submit cookie CSRF protection (pure ASGI, safe for streaming responses)."""

    def __init__(self, app: ASGIApp, secure: bool = False) -> None:
        self.app = app
        self.secure = secure

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        cookie_token = request.cookies.get(CSRF_COOKIE)

        if request.method not in SAFE_METHODS and not request.url.path.startswith(EXEMPT_PREFIXES):
            header_token = request.headers.get(CSRF_HEADER)
            if not cookie_token or not header_token or not secrets.compare_digest(cookie_token, header_token):
                await JSONResponse({"detail": "CSRF validation failed"}, status_code=403)(scope, receive, send)
                return

        if cookie_token:
            await self.app(scope, receive, send)
            return

        token = new_csrf_token()

        async def send_with_cookie(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # Don't clobber a token the endpoint itself just issued (e.g. login rotation).
                existing = [v for k, v in headers.items() if k == "set-cookie" and v.startswith(f"{CSRF_COOKIE}=")]
                if not existing:
                    headers.append("set-cookie", csrf_cookie_header(token, self.secure))
            await send(message)

        await self.app(scope, receive, send_with_cookie)
