from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The dashboard is a locally built React app (frontend/dist): scripts only from this origin,
# and no inline scripts (the theme pre-paint script is an external file).
# style-src keeps 'unsafe-inline' for <style> elements injected at runtime by Radix (scroll lock)
# and sonner (toasts). Style injection can't run code, and img/connect/font stay 'self', so there
# is no channel to exfiltrate through CSS. A nonce would need per-request HTML templating.
CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

# The Agent Office developer pages (off in production: they answer 404 there) need two exceptions, and only
# they get them; its JSON feed and assets keep the dashboard policy:
# - inline scripts, until the page's own are moved into a file;
# - one exact Tailwind build URL: a path-specific source, not the whole www.gstatic.com host.
# Fetches stay same-origin: the page is served by this app, so no localhost wildcards that would let it reach
# other local services (the telephony service, Asterisk). object-src, frame-ancestors and base-uri as above.
OFFICE_PAGES = frozenset({"/office", "/agent-office", "/api/agent-office/ui", "/api/agent-office/visualizer"})
OFFICE_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, hsts: bool = False) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        csp_header = OFFICE_CSP if scope.get("path", "") in OFFICE_PAGES else CSP

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
                headers.setdefault("Content-Security-Policy", csp_header)
                if self.hsts:
                    headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            await send(message)

        await self.app(scope, receive, send_with_headers)
