import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import User, UserRole
from backend.services.auth_service import hash_password, validate_password_strength

LOOPBACK = frozenset({"127.0.0.1", "::1"})


def seed_super_admin(db: Session, email: str, password: str, full_name: str) -> bool:
    """Create the super-admin account. Returns False if that email already exists."""
    email = email.strip().lower()
    validate_password_strength(password)
    if db.scalar(select(User).where(User.email == email)) is not None:
        return False
    db.add(User(
        email=email, hashed_password=hash_password(password), full_name=full_name,
        role=UserRole.super_admin, tenant_id=None,
    ))
    db.commit()
    return True


def needs_first_admin(db: Session) -> bool:
    """No super admin yet: the dashboard's first visit creates one (routers/first_run.py)."""
    return db.scalar(select(User.id).where(User.role == UserRole.super_admin).limit(1)) is None


def _normalised(code: str) -> str:
    """People type codes with or without the dashes, in either case."""
    return "".join(ch for ch in code.upper() if ch.isalnum())


def may_create_first_admin(given_code: str, client_host: str | None) -> bool:
    """With SETUP_CODE set (the installer sets one), only someone who has it. Without, only a visitor on this
    computer, where Keevah runs (the packaged app, a developer): never someone else on the network."""
    if settings.setup_code.strip():
        expected = _normalised(settings.setup_code)
        return bool(expected) and secrets.compare_digest(_normalised(given_code).encode(), expected.encode())
    return client_host in LOOPBACK
