import re
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from jose import JWTError, jwt
from passlib.context import CryptContext

from backend.config import settings

ALGORITHM = "HS256"
ACCESS_TOKEN_TTL = timedelta(minutes=15)
REFRESH_TOKEN_TTL = timedelta(days=7)
MIN_PASSWORD_LENGTH = 12

_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=12)
# Verified against when the account does not exist, so response timing does not
# reveal which emails are registered.
_DUMMY_HASH = _pwd_context.hash("dummy-password-for-timing-0!A")


def hash_password(plain: str) -> str:
    return _pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return _pwd_context.verify(plain, hashed)


def burn_password_check(plain: str) -> None:
    _pwd_context.verify(plain, _DUMMY_HASH)


def validate_password_strength(password: str, min_length: int = MIN_PASSWORD_LENGTH, require_mix: bool = True) -> str:
    """The sign-in security policy sets min_length and require_mix; the defaults are its defaults."""
    problems = []
    if len(password) < min_length:
        problems.append(f"at least {min_length} characters")
    if require_mix:
        for pattern, need in ((r"[A-Z]", "an uppercase letter"), (r"[a-z]", "a lowercase letter"),
                              (r"\d", "a digit"), (r"[^A-Za-z0-9]", "a special character")):
            if not re.search(pattern, password):
                problems.append(need)
    if problems:
        raise ValueError("Password must contain " + ", ".join(problems))
    return password


def _encode(data: dict, token_type: str, ttl: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {**data, "type": token_type, "iat": now, "exp": now + ttl}
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=ALGORITHM)


def create_access_token(data: dict, ttl: timedelta = ACCESS_TOKEN_TTL) -> str:
    return _encode(data, "access", ttl)


def create_refresh_token(data: dict, ttl: timedelta = REFRESH_TOKEN_TTL) -> str:
    return _encode(data, "refresh", ttl)


def decode_token(token: str, expected_type: str = "access") -> dict:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired credentials"
    )
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[ALGORITHM])
    except JWTError:
        raise credentials_error from None
    if payload.get("type") != expected_type or "sub" not in payload:
        raise credentials_error
    return payload
