"""The server's own Google and Microsoft OAuth apps. Keevah is self-hosted, so each server's operator registers their
own and enters them in Settings → Calendar apps; kept as SystemSetting "calendar_apps", client secrets encrypted."""
import logging
from dataclasses import dataclass
from typing import Annotated

from cryptography.fernet import InvalidToken
from fastapi import Request
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.orm import Session

from backend.models import SystemSetting, User
from backend.services.crypto import decrypt_secret, encrypt_value
from backend.services.public_links import public_url

log = logging.getLogger(__name__)
KEY = "calendar_apps"
CALLBACK_PATH = "/calendar/callback"  # the dashboard page Google and Microsoft send people back to
PROVIDERS = ("google", "microsoft")

ClientId = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^[A-Za-z0-9._\-]*$")]
ClientSecret = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
# "common", "organizations", a domain or a directory id.
DirectoryTenant = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100,
                                                   pattern=r"^[A-Za-z0-9.\-]+$")]


class GoogleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: ClientId
    client_secret: ClientSecret | None = None


class MicrosoftIn(GoogleIn):
    tenant: DirectoryTenant | None = None


class CalendarAppsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    google: GoogleIn | None = None
    microsoft: MicrosoftIn | None = None


class GoogleOut(BaseModel):
    client_id: str | None
    has_secret: bool


class MicrosoftOut(GoogleOut):
    tenant: str


class CalendarAppsOut(BaseModel):
    redirect_uri: str
    google: GoogleOut
    microsoft: MicrosoftOut


@dataclass(frozen=True)
class App:
    provider: str
    client_id: str
    client_secret: str
    tenant: str = "common"  # Microsoft only


def redirect_uri(request: Request | None = None) -> str:
    """Where Google and Microsoft send people back: PUBLIC_BASE_URL's, else the address this request came in on."""
    url = public_url(CALLBACK_PATH)
    if url:
        return url
    base = str(request.base_url).rstrip("/") if request is not None else "http://localhost:8000"
    return base + CALLBACK_PATH


def _raw(db: Session) -> dict:
    row = db.get(SystemSetting, KEY)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


def get_app(db: Session, provider: str) -> App | None:
    """The provider's app with its secret, or None when it isn't set up (or the secret can't be read here)."""
    entry = _raw(db).get(provider) or {}
    if not entry.get("client_id") or not entry.get("client_secret_enc"):
        return None
    try:
        secret = decrypt_secret(entry["client_secret_enc"])
    except InvalidToken:
        log.warning("The %s calendar app's secret can't be decrypted (moved servers?): enter it again", provider)
        return None
    return App(provider, entry["client_id"], secret, entry.get("tenant") or "common")


def configured(db: Session) -> dict[str, bool]:
    return {p: get_app(db, p) is not None for p in PROVIDERS}


def state(db: Session, request: Request | None) -> CalendarAppsOut:
    raw = _raw(db)
    google, microsoft = raw.get("google") or {}, raw.get("microsoft") or {}
    return CalendarAppsOut(
        redirect_uri=redirect_uri(request),
        google=GoogleOut(client_id=google.get("client_id"), has_secret=bool(google.get("client_secret_enc"))),
        microsoft=MicrosoftOut(client_id=microsoft.get("client_id"),
                               has_secret=bool(microsoft.get("client_secret_enc")),
                               tenant=microsoft.get("tenant") or "common"),
    )


class MissingSecret(ValueError):
    def __init__(self, provider: str) -> None:
        super().__init__(provider)
        self.provider = provider


def save(db: Session, body: CalendarAppsUpdate, actor: User) -> list[str]:
    """Stores what was sent; returns which providers changed (for the audit line). The caller commits. A blank client
    ID removes that provider; a new client ID needs its secret."""
    raw = _raw(db)
    changed = []
    for provider in PROVIDERS:
        given = getattr(body, provider)
        if given is None:
            continue
        changed.append(provider)
        if not given.client_id:
            raw.pop(provider, None)
            continue
        entry = dict(raw.get(provider) or {})
        if given.client_secret:
            entry["client_secret_enc"] = encrypt_value(given.client_secret)
        elif not entry.get("client_secret_enc") or entry.get("client_id") != given.client_id:
            raise MissingSecret(provider)
        entry["client_id"] = given.client_id
        if provider == "microsoft":
            entry["tenant"] = getattr(given, "tenant", None) or entry.get("tenant") or "common"
        raw[provider] = entry
    row = db.get(SystemSetting, KEY)
    if row is None:
        db.add(SystemSetting(key=KEY, value=raw, updated_by=actor.id))
    else:
        row.value = raw
        row.updated_by = actor.id
    return changed
