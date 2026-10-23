from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend import models  # noqa: F401  (registers tables)
from backend.config import settings
from backend.database import Base, engine, run_migrations
from backend.middleware.csrf import CSRFMiddleware
from backend.middleware.rate_limit import attach_to_app
from backend.middleware.security_headers import SecurityHeadersMiddleware
from backend.routers import audit, auth, call_logs, dashboard, internal, system, tenants, users, voices
from backend.spa import register_spa


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    run_migrations(engine)
    yield


def create_app() -> FastAPI:
    prod = settings.is_production
    app = FastAPI(
        title="Keevah",
        lifespan=lifespan,
        docs_url=None if prod else "/docs",
        redoc_url=None,
        openapi_url=None if prod else "/openapi.json",
    )

    # add_middleware prepends: the last one added runs first (outermost).
    attach_to_app(app)
    app.add_middleware(CSRFMiddleware, secure=prod)
    app.add_middleware(SecurityHeadersMiddleware, hsts=prod)

    app.include_router(auth.router)
    app.include_router(tenants.router)
    app.include_router(users.router)
    app.include_router(voices.router)
    app.include_router(call_logs.router)
    app.include_router(internal.router)
    app.include_router(dashboard.router)
    app.include_router(audit.router)
    app.include_router(system.router)
    # Last: the React dashboard answers every path the API routers didn't.
    register_spa(app)
    return app


app = create_app()
