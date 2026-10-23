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
