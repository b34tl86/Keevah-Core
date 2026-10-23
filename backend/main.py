from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from backend import models  # noqa: F401  (registers tables)
from backend.config import settings
from backend.database import Base, engine
from backend.dependencies import LoginRedirect, PageForbidden
from backend.middleware.csrf import CSRFMiddleware
from backend.middleware.rate_limit import attach_to_app
from backend.middleware.security_headers import SecurityHeadersMiddleware
from backend.routers import auth, call_logs, dashboard, internal, tenants, users
from backend.web import STATIC_DIR, templates


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    yield


def create_app() -> FastAPI:
    prod = settings.is_production
    app = FastAPI(
        title="NextGen Receptionist",
        lifespan=lifespan,
        docs_url=None if prod else "/docs",
        redoc_url=None,
        openapi_url=None if prod else "/openapi.json",
    )

    # add_middleware prepends: the last one added runs first (outermost).
    attach_to_app(app)
    app.add_middleware(CSRFMiddleware, secure=prod)
    app.add_middleware(SecurityHeadersMiddleware, hsts=prod)

    @app.exception_handler(LoginRedirect)
    async def _login_redirect(_request: Request, exc: LoginRedirect):
        return RedirectResponse(f"/login?next={quote(exc.next_path)}", status_code=303)

    @app.exception_handler(PageForbidden)
    async def _page_forbidden(request: Request, _exc: PageForbidden):
        return templates.TemplateResponse(request, "error.html", {"code": 403}, status_code=403)

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(auth.router)
    app.include_router(tenants.router)
    app.include_router(users.router)
    app.include_router(call_logs.router)
    app.include_router(internal.router)
    app.include_router(dashboard.router)
    return app


app = create_app()
