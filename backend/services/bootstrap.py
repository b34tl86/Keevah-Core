from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import User, UserRole
from backend.services.auth_service import hash_password, validate_password_strength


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
