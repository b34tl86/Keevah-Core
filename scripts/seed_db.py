"""Create all tables and the initial super-admin account.

Usage (from the project root):  python -m scripts.seed_db
Reads SUPER_ADMIN_EMAIL / SUPER_ADMIN_PASSWORD / SUPER_ADMIN_NAME from .env.
"""
import sys

from backend import models  # noqa: F401  (registers tables on Base.metadata)
from backend.config import settings
from backend.database import Base, SessionLocal, engine, run_migrations
from backend.services.bootstrap import seed_super_admin


def main() -> int:
    Base.metadata.create_all(engine)
    run_migrations(engine)
    print("Database tables are ready.")

    if not settings.super_admin_email or not settings.super_admin_password:
        print("SUPER_ADMIN_EMAIL / SUPER_ADMIN_PASSWORD not set; skipping super-admin seed.")
        return 0

    with SessionLocal() as db:
        try:
            created = seed_super_admin(
                db, settings.super_admin_email, settings.super_admin_password, settings.super_admin_name
            )
        except ValueError as exc:
            print(f"SUPER_ADMIN_PASSWORD rejected: {exc}", file=sys.stderr)
            return 1

    if created:
        print(f"Super-admin created: {settings.super_admin_email.lower()}")
        print("Sign in, then remove SUPER_ADMIN_PASSWORD from .env.")
    else:
        print(f"Super-admin {settings.super_admin_email.lower()} already exists; nothing to do.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
