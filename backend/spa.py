"""Serves the React dashboard (frontend/dist) on the same origin as the API.

Same-origin keeps the session cookies (SameSite=Strict), the CSRF cookie and the SSE stream
working unchanged. index.html is public: it holds no data. Every /api route still enforces
authentication and roles, and the SPA's route guards only decide what to show.
"""
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

PROJECT_DIR = Path(__file__).resolve().parent.parent
# Module-level so tests can point it at a stub build (see tests/conftest.py).
DIST_DIR = PROJECT_DIR / "frontend" / "dist"

# Paths the SPA never answers: an unknown /api/... must stay a JSON 404, not an HTML page.
# The refresh cookie is scoped to /auth, so no client route may live under it either.
RESERVED_PREFIXES = ("api", "auth", "internal", "assets", "static", "docs", "redoc", "openapi.json")

IMMUTABLE = "public, max-age=31536000, immutable"  # hashed filenames: safe to cache forever
NO_CACHE = "no-cache"  # always revalidate, so a deploy is picked up on the next load

# Root files whose type the OS guesses wrong or not at all.
MEDIA_TYPES = {".webmanifest": "application/manifest+json"}

NOT_BUILT = "The dashboard hasn't been built. Run: cd frontend && npm ci && npm run build"


def _dist() -> Path:
    return DIST_DIR.resolve()


def _file_in(root: Path, relative: str) -> Path | None:
    """`relative` inside `root`, only if it's an existing regular file (blocks ../ traversal)."""
    if not relative or "\x00" in relative:
        return None
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    return candidate


def _not_found() -> JSONResponse:
    return JSONResponse({"detail": "Not Found"}, status_code=404)


def register_spa(app: FastAPI) -> None:
    """Call last in create_app(): these routes match anything the API routers didn't.

    Included as a router (not added straight onto the app) like every other route: the rate-limit
    middleware looks routes up on app.routes, and a bare catch-all there would match every request.
    """
    app.include_router(_build_router())


def _build_router() -> APIRouter:
    router = APIRouter()

    @router.api_route("/assets/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def spa_asset(path: str):
        file = _file_in(_dist() / "assets", path)
        if file is None:
            return _not_found()
        return FileResponse(file, headers={"Cache-Control": IMMUTABLE})

    @router.api_route(
        "/{path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    def spa_page(request: Request, path: str):
        first = path.split("/", 1)[0]
        if request.method not in ("GET", "HEAD") or first in RESERVED_PREFIXES:
            return _not_found()

        root = _dist()
        last = path.rsplit("/", 1)[-1]
        if "." in last:
            # Looks like a file (favicon.svg, theme-init.js): serve it from the build or 404.
            # Never answer a missing file with index.html; browsers would try to parse HTML as JS.
            file = _file_in(root, path)
            if file is None:
                return _not_found()
            return FileResponse(file, media_type=MEDIA_TYPES.get(file.suffix), headers={"Cache-Control": NO_CACHE})

        index = root / "index.html"
        if not index.is_file():
            raise HTTPException(status_code=503, detail=NOT_BUILT)
        return FileResponse(index, media_type="text/html", headers={"Cache-Control": NO_CACHE})

    return router
