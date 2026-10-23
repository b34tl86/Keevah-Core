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

import pytest  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from backend.database import Base, get_engine  # noqa: E402
from backend.models import Tenant  # noqa: E402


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
