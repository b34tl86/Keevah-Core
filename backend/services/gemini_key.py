"""The Google Gemini API key every call, summary, recording and knowledge lookup uses.

A super admin enters it in the dashboard (the first-run setup, or Settings > AI models); it is kept encrypted as
SystemSetting "gemini_api_key" and sent to the telephony service with each call's settings, so a change applies
from the next call without a restart. Until one is entered, GEMINI_API_KEY in .env applies (the packaged app and
manual installs set it there).
"""
import logging
from typing import Annotated, Literal

import httpx
from cryptography.fernet import InvalidToken
from pydantic import BaseModel, StringConstraints
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import SystemSetting, User
from backend.services.crypto import decrypt_secret, encrypt_value

log = logging.getLogger(__name__)
KEY = "gemini_api_key"
HELP_KEY = "guide_gemini_api_key"  # Ask for help's own, optional: never sent to the telephony service
MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
ENV_PLACEHOLDER = "your-gemini-api-key-here"  # .env.example's

# Google's keys are letters, digits, "-" and "_" (about 39 characters); this only keeps out what can't be one.
ApiKey = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._-]{20,200}$")]
Verdict = Literal["ok", "refused", "unreachable"]


class GeminiKeyState(BaseModel):
    configured: bool
    source: Literal["dashboard", "server"] | None  # server: GEMINI_API_KEY in .env
    last4: str | None  # the key's last four characters, so people can tell which one it is


class GeminiKeyUpdate(BaseModel):
    api_key: ApiKey


def _env_key() -> str:
    key = settings.gemini_api_key.strip()
    return "" if key == ENV_PLACEHOLDER else key


def _stored(db: Session, name: str = KEY) -> str:
    row = db.get(SystemSetting, name)
    if row is None or not row.value.get("key_enc"):
        return ""
    try:
        return decrypt_secret(row.value["key_enc"])
    except InvalidToken:
        log.warning("The stored %s can't be decrypted (DB_ENCRYPT_KEY changed?); using the next key", name)
        return ""


def current(db: Session | None = None) -> str:
    """The key to use: the dashboard's, else .env's; "" when neither is set. Without a session it opens its own,
    and a database it can't read (not created yet) means .env's."""
    if db is not None:
        return _stored(db) or _env_key()
    from backend.database import SessionLocal

    try:
        with SessionLocal() as own:
            return _stored(own) or _env_key()
    except SQLAlchemyError:
        return _env_key()


def state(db: Session) -> GeminiKeyState:
    stored = _stored(db)
    key = stored or _env_key()
    source = ("dashboard" if stored else "server") if key else None
    return GeminiKeyState(configured=bool(key), source=source, last4=key[-4:] if key else None)


def for_help(db: Session) -> str:
    """Ask for help's key: its own when one is saved, else the calls'. A saved one that fails or reaches its limit is
    not swapped for the calls' key: keeping help off their quota is the point of it."""
    return _stored(db, HELP_KEY) or current(db)


def help_state(db: Session) -> GeminiKeyState:
    key = _stored(db, HELP_KEY)
    return GeminiKeyState(configured=bool(key), source="dashboard" if key else None, last4=key[-4:] if key else None)


def remove_help(db: Session) -> bool:
    """Whether there was one to remove; the caller audits and commits."""
    row = db.get(SystemSetting, HELP_KEY)
    if row is None:
        return False
    db.delete(row)
    return True


def save(db: Session, key: str, actor: User, name: str = KEY) -> None:
    """Stores the key encrypted; the caller audits and commits."""
    value = {"key_enc": encrypt_value(key.strip())}
    row = db.get(SystemSetting, name)
    if row is None:
        db.add(SystemSetting(key=name, value=value, updated_by=actor.id))
    else:
        row.value = value
        row.updated_by = actor.id


async def check(key: str, timeout: float = 10) -> Verdict:
    """Asks Google whether it accepts the key (lists the models; costs nothing). The key travels in a header, never
    in the URL, so it can't end up in a log line."""
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(MODELS_URL, headers={"x-goog-api-key": key.strip()})
    except httpx.HTTPError:
        return "unreachable"
    if response.status_code == 200:
        return "ok"
    if response.status_code in (400, 401, 403):
        return "refused"
    return "unreachable"
