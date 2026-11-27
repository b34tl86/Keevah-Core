"""A size limit on report request bodies (a pasted list of caller numbers), checked before the app reads a byte.

The body's declared length decides: over the limit is 413, and a chunked body is 411, even with a length too. Uvicorn
(h11) never passes on more bytes than the declared length, so the length bounds what the app reads. A request with
neither a length nor chunked encoding has no body, and passes.
"""
import json

from starlette.types import ASGIApp, Receive, Scope, Send

BODY_TOO_BIG = "A list of caller numbers can be up to 1 MB."
LENGTH_REQUIRED = "Send the request with its length."
_WITH_BODY = frozenset({"POST", "PUT", "PATCH"})


class BodyLimit:
    def __init__(self, app: ASGIApp, *, prefix: str = "/api/reports", max_bytes: int = 1_048_576) -> None:
        self.app = app
        self.prefix = prefix
        self.max_bytes = max_bytes

    def _covers(self, scope: Scope) -> bool:
        path = scope.get("path", "")
        return (scope["type"] == "http" and scope.get("method") in _WITH_BODY
                and (path == self.prefix or path.startswith(self.prefix + "/")))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self._covers(scope):
            await self.app(scope, receive, send)
            return
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        length = headers.get(b"content-length")
        if b"transfer-encoding" in headers:  # with or without a length: under h11 the chunked body wins (T-E beats C-L)
            await _refuse(send, 411, LENGTH_REQUIRED)
            return
        if length is not None:
            try:
                size = int(length)
            except ValueError:
                await _refuse(send, 411, LENGTH_REQUIRED)
                return
            if size > self.max_bytes:
                await _refuse(send, 413, BODY_TOO_BIG)
                return
        await self.app(scope, receive, send)


async def _refuse(send: Send, status: int, detail: str) -> None:
    """The reply FastAPI would give for an HTTPException: {"detail": ...}."""
    body = json.dumps({"detail": detail}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})
