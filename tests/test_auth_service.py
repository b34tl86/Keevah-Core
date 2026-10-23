from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from freezegun import freeze_time

from backend.services.auth_service import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    validate_password_strength,
    verify_password,
)


def test_hash_and_verify_password():
    hashed = hash_password("TestPassword!123")
    assert hashed != "TestPassword!123"
    assert verify_password("TestPassword!123", hashed) is True
    assert verify_password("wrong", hashed) is False


def test_bcrypt_cost_factor_is_12():
    assert hash_password("TestPassword!123").startswith("$2b$12$")


def test_create_and_decode_access_token():
    token = create_access_token({"sub": "7", "ver": 0})
    payload = decode_token(token)
    assert payload["sub"] == "7"
    assert payload["type"] == "access"


def test_access_token_expires_after_15_minutes():
    with freeze_time("2026-01-01 12:00:00"):
        token = create_access_token({"sub": "1"})
    with freeze_time("2026-01-01 12:14:00"):
        assert decode_token(token)["sub"] == "1"
    with freeze_time("2026-01-01 12:16:00"):
        with pytest.raises(HTTPException) as exc:
            decode_token(token)
        assert exc.value.status_code == 401


def test_refresh_token_has_7_day_expiry():
    token = create_refresh_token({"sub": "1", "jti": "abc"})
    payload = decode_token(token, expected_type="refresh")
    exp = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
    remaining = exp - datetime.now(tz=timezone.utc)
    assert 6 < remaining.total_seconds() / 86400 <= 7
    assert payload["jti"] == "abc"


def test_refresh_token_rejected_as_access_token():
    token = create_refresh_token({"sub": "1", "jti": "abc"})
    with pytest.raises(HTTPException) as exc:
        decode_token(token)
    assert exc.value.status_code == 401


def test_tampered_token_rejected():
    token = create_access_token({"sub": "1"})
    head, body, sig = token.split(".")
    with pytest.raises(HTTPException):
        decode_token(f"{head}.{body}.{sig[::-1]}")


@pytest.mark.parametrize("weak", ["Short!1A", "alllowercase!123", "ALLUPPERCASE!123", "NoDigitsHere!!", "NoSpecial12345A"])
def test_weak_passwords_rejected(weak):
    with pytest.raises(ValueError):
        validate_password_strength(weak)


def test_strong_password_accepted():
    assert validate_password_strength("Str0ng!Passw0rd") == "Str0ng!Passw0rd"
