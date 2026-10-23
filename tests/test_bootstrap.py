import pytest
from sqlalchemy import select

from backend.models import User, UserRole
from backend.services.auth_service import verify_password
from backend.services.bootstrap import seed_super_admin


def test_seed_creates_super_admin_once(db):
    assert seed_super_admin(db, "Root@Example.com", "Sup3r!Secret99", "Root") is True
    assert seed_super_admin(db, "root@example.com", "Sup3r!Secret99", "Root") is False

    users = db.scalars(select(User)).all()
    assert len(users) == 1
    assert users[0].email == "root@example.com"
    assert users[0].role == UserRole.super_admin
    assert users[0].tenant_id is None
    assert verify_password("Sup3r!Secret99", users[0].hashed_password)


def test_seed_rejects_weak_password(db):
    with pytest.raises(ValueError):
        seed_super_admin(db, "root@example.com", "weak", "Root")
