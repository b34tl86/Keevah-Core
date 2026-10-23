import pytest
from pydantic import ValidationError

REQUIRED = {
    "GEMINI_API_KEY": "test-key",
    "JWT_SECRET_KEY": "a" * 32,
    "DB_ENCRYPT_KEY": "test-fernet-key",
    "INTERNAL_API_SECRET": "internal-secret-0123",
}


def _set_env(monkeypatch, **overrides):
    for key, value in {**REQUIRED, **overrides}.items():
        monkeypatch.setenv(key, value)


def test_settings_loads_required_fields(monkeypatch):
    _set_env(monkeypatch)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    from backend.config import Settings

    s = Settings(_env_file=None)
    assert s.gemini_api_key == "test-key"
    assert s.environment == "development"
    # Models a new install can use today; the old gemini-2.0 defaults are retired (verified 2026-10-23).
    assert s.gemini_live_model == "gemini-3.8-live"
    assert s.gemini_summary_model == "gemini-3.5-flash"
    assert s.gemini_summary_fallback_model == "gemini-3.1-flash-lite"  # used when the main one is busy
    assert s.is_production is False


def test_settings_rejects_short_jwt_secret(monkeypatch):
    _set_env(monkeypatch, JWT_SECRET_KEY="too-short")
    from backend.config import Settings

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_production_flag(monkeypatch):
    _set_env(monkeypatch, ENVIRONMENT="production")
    from backend.config import Settings

    assert Settings(_env_file=None).is_production is True
