"""API tokens (#40): keys other systems use to read an organisation's calls and messages through /api/v1.

A token looks like kv_<12 hex>_<secret>. The 12 hex characters find its row; only the sha256 of the whole token is
kept, so a token is shown once, when it's made, and can never be shown again. Each token belongs to one organisation
and can only ever reach that organisation's data, within its scopes.
"""
import hashlib
import re
import secrets
import time
from datetime import datetime, timedelta

from fastapi import HTTPException, status
from limits import parse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.middleware.rate_limit import limiter
from backend.models import ApiToken, Tenant
from backend.permissions import Cap

# Each scope, and the capability whoever makes a token with it must hold themselves.
SCOPES: dict[str, Cap] = {
    "calls:read": Cap.CALLS_VIEW,
    "messages:read": Cap.CALLS_VIEW,
    "messages:write": Cap.CALLS_MARK_RETURNED,
}
EXPIRY_DAYS = (30, 90, 365)  # or never (None)
MAX_TOKENS = 25  # live (not revoked) tokens per organisation
RATE = parse("120/minute")  # per token
LAST_USED_EVERY = timedelta(minutes=1)  # last_used_at is written at most this often

_FORMAT = re.compile(r"^kv_([0-9a-f]{12})_([A-Za-z0-9_-]{30,})$")
INVALID = "This API token isn't valid. It may have expired or been revoked."
MISSING = "Send an API token in the Authorization header: Bearer kv_…"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> tuple[str, str]:
    """(lookup, the whole token)."""
    lookup = secrets.token_hex(6)
    return lookup, f"kv_{lookup}_{secrets.token_urlsafe(32)}"


def create(db: Session, tenant_id: int, name: str, scopes: list[str], expires_in_days: int | None,
           created_by: str | None) -> tuple[ApiToken, str]:
    lookup, token = new_token()
    row = ApiToken(tenant_id=tenant_id, name=name, lookup=lookup, token_hash=hash_token(token),
                   scopes=sorted(set(scopes)), created_by=created_by,
                   expires_at=None if expires_in_days is None else utcnow() + timedelta(days=expires_in_days))
    db.add(row)
    return row, token


def is_live(row: ApiToken, now: datetime) -> bool:
    return row.revoked_at is None and (row.expires_at is None or row.expires_at > now)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def authenticate(db: Session, authorization: str | None) -> tuple[ApiToken, Tenant]:
    """The token in an Authorization header, its organisation switched on. 401 for anything else. Cookies are
    never looked at."""
    scheme, _, value = (authorization or "").strip().partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        raise _unauthorized(MISSING)
    token = value.strip()
    match = _FORMAT.match(token)
    if match is None:
        raise _unauthorized(INVALID)
    row = db.scalar(select(ApiToken).where(ApiToken.lookup == match.group(1)))
    now = utcnow()
    if row is None or not secrets.compare_digest(row.token_hash, hash_token(token)) or not is_live(row, now):
        raise _unauthorized(INVALID)
    tenant = db.get(Tenant, row.tenant_id)
    if tenant is None or not tenant.is_active:
        raise _unauthorized(INVALID)
    if row.last_used_at is None or now - row.last_used_at >= LAST_USED_EVERY:
        row.last_used_at = now
        db.commit()
    return row, tenant


def check_rate(row: ApiToken) -> None:
    if not limiter.enabled:
        return
    if limiter.limiter.hit(RATE, "api-token", row.lookup):
        return
    reset_at, _remaining = limiter.limiter.get_window_stats(RATE, "api-token", row.lookup)
    retry = max(1, int(reset_at - time.time()) + 1)
    raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests with this token. Try again shortly.",
                        headers={"Retry-After": str(retry)})
