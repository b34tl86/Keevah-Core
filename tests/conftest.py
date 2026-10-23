import functools
import os

from cryptography.fernet import Fernet

# Must run before any backend module is imported: backend.config builds its
# settings singleton at import time.
os.environ.setdefault("GEMINI_API_KEY", "test-gemini-key")
os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-" + "x" * 32)
os.environ.setdefault("DB_ENCRYPT_KEY", Fernet.generate_key().decode())
os.environ.setdefault("INTERNAL_API_SECRET", "test-internal-secret-123")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("INTERNAL_ALLOWED_CLIENTS", '["127.0.0.1", "::1", "testclient"]')

import pytest  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from backend.database import Base, get_engine  # noqa: E402
from backend.models import Tenant  # noqa: E402


SPA_INDEX = "<!doctype html><title>Keevah</title><div id=root></div>"


@pytest.fixture(scope="session")
def spa_build(tmp_path_factory):
    """A stand-in for frontend/dist, so the suite never needs Node or a real build."""
    dist = tmp_path_factory.mktemp("dist")
    (dist / "assets").mkdir()
    (dist / "index.html").write_text(SPA_INDEX)
    (dist / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (dist / "theme-init.js").write_text("// theme")
    (dist / "assets" / "index-abc123.js").write_text("console.log('app')")
    return dist


@pytest.fixture(autouse=True)
def _serve_stub_spa(spa_build, monkeypatch):
    import backend.spa

    monkeypatch.setattr(backend.spa, "DIST_DIR", spa_build)


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    from backend.middleware.rate_limit import limiter

    limiter.reset()
    yield


@pytest.fixture
def engine():
    eng = get_engine("sqlite://")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine):
    with Session(engine) as session:
        yield session


def make_tenant(db, name="Test Corp", subdomain="test") -> Tenant:
    t = Tenant(
        name=name, subdomain=subdomain, pbx_host="127.0.0.1", ami_username="ami",
        ami_password_enc="enc", ai_persona_prompt="You are a receptionist.",
        ai_fallback_extension="100", department_extensions={"billing": "1001", "support": "1002"},
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def tenant(db):
    return make_tenant(db)


DEFAULT_PASSWORD = "C0rrect!Horse99"


@functools.lru_cache(maxsize=8)
def _hash(password: str) -> str:
    from backend.services.auth_service import hash_password

    return hash_password(password)


def make_user(db, email, role, tenant=None, password=DEFAULT_PASSWORD, is_active=True):
    from backend.models import User

    u = User(
        email=email, hashed_password=_hash(password), full_name=email.split("@")[0].title(),
        role=role, tenant_id=tenant.id if tenant else None, is_active=is_active,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def app(engine):
    from sqlalchemy.orm import sessionmaker

    from backend.dependencies import get_db
    from backend.main import create_app

    TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _get_db():
        with TestSession() as session:
            yield session

    application = create_app()
    application.dependency_overrides[get_db] = _get_db
    return application


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient

    return TestClient(app)


def login(client, email, password=DEFAULT_PASSWORD):
    # Any response sets the CSRF cookie when it's missing; /auth/me is cheap and needs no build.
    csrf = client.get("/auth/me").cookies.get("csrf_token") or client.cookies.get("csrf_token")
    return client.post("/auth/login", json={"email": email, "password": password}, headers={"X-CSRF-Token": csrf})


def csrf_headers(client) -> dict:
    token = client.cookies.get("csrf_token")
    if not token:
        client.get("/auth/me")
        token = client.cookies.get("csrf_token")
    return {"X-CSRF-Token": token}


TEST_COOKIE_DOMAIN = "testserver.local"  # the domain TestClient's jar stores server cookies under


def set_cookie(client, name, value, path="/"):
    """Replace (not shadow) a cookie the server may already have set."""
    client.cookies.set(name, value, domain=TEST_COOKIE_DOMAIN, path=path)


def authenticate(client, user):
    """Give the client a valid session for `user` without spending login rate limit."""
    from sqlalchemy.orm import object_session

    from backend.services.auth_service import create_access_token
    from backend.services.session_service import start_session

    db = object_session(user)
    session = start_session(db, user)
    db.commit()
    claims = {"sub": str(user.id), "ver": user.session_version, "sid": session.id}
    set_cookie(client, "access_token", create_access_token(claims))
    set_cookie(client, "csrf_token", "test-csrf-token")
    return client


def make_call_log(db, tenant, **overrides):
    from datetime import datetime

    from backend.models import CallLog, Disposition

    fields = {
        "caller_id": "+15550001111", "caller_name": "John Smith", "caller_company": "Globex",
        "reference_number": "INV-1001", "intent_detected": "billing_inquiry",
        "disposition": Disposition.completed, "duration_seconds": 90,
        "started_at": datetime(2026, 10, 20, 9, 30), "ai_summary": "Asked about an invoice.",
        **overrides,
    }
    log = CallLog(tenant_id=tenant.id, **fields)
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


@pytest.fixture
def super_admin(db):
    from backend.models import UserRole

    return make_user(db, "root@example.com", UserRole.super_admin)


@pytest.fixture
def admin(db, tenant):
    from backend.models import UserRole

    return make_user(db, "admin@test.com", UserRole.admin, tenant)


@pytest.fixture
def viewer(db, tenant):
    from backend.models import UserRole

    return make_user(db, "viewer@test.com", UserRole.viewer, tenant)


@pytest.fixture
def super_admin_client(app, super_admin):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), super_admin)


@pytest.fixture
def admin_client(app, admin):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), admin)


@pytest.fixture
def viewer_client(app, viewer):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), viewer)
