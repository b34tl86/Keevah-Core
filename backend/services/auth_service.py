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


def validate_password_strength(password: str) -> str:
    problems = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"at least {MIN_PASSWORD_LENGTH} characters")
    if not re.search(r"[A-Z]", password):
        problems.append("an uppercase letter")
    if not re.search(r"[a-z]", password):
        problems.append("a lowercase letter")
    if not re.search(r"\d", password):
        problems.append("a digit")
    if not re.search(r"[^A-Za-z0-9]", password):
        problems.append("a special character")
    if problems:
        raise ValueError("Password must contain " + ", ".join(problems))
    return password


def _encode(data: dict, token_type: str, ttl: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {**data, "type": token_type, "iat": now, "exp": now + ttl}
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=ALGORITHM)


def create_access_token(data: dict) -> str:
    return _encode(data, "access", ACCESS_TOKEN_TTL)


def create_refresh_token(data: dict) -> str:
    return _encode(data, "refresh", REFRESH_TOKEN_TTL)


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
