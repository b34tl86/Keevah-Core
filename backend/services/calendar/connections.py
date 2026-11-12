"""An organisation's connected calendars: connecting one (OAuth authorization code flow with PKCE), keeping its tokens
fresh, and noticing when it stops working so the dashboard can offer "Reconnect".

The sign-in's `state` is a one-off random value stored with the PKCE verifier, the person and their browser session.
Google or Microsoft sends the browser back to the dashboard's /calendar/callback page, which posts state and code to
finish() from the same signed-in session (cookies and the CSRF header): someone else's code, an old state, or a state
started in another session is refused.
"""
import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import TypeVar

from cryptography.fernet import InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import CalendarConnection, CalendarOAuthState, Tenant, User
from backend.permissions import Cap
from backend.services import audit_service
from backend.services.calendar import apps, providers
from backend.services.crypto import decrypt_secret, encrypt_value
from backend.services.scope import resolve_scope

log = logging.getLogger(__name__)
STATE_MINUTES = 10
EARLY_REFRESH = timedelta(seconds=90)
MAX_CALENDARS = 50
OWNER_KINDS = ("organisation", "department", "person")
T = TypeVar("T")
_refreshing: dict[int, asyncio.Lock] = {}


class ConnectError(ValueError):
    """Why a calendar couldn't be connected, in words for the person."""


def owners(tenant: Tenant) -> dict[str, list[str]]:
    people = sorted({p.get("name") for p in tenant.staff_directory or [] if isinstance(p, dict) and p.get("name")})
    return {"departments": sorted(tenant.department_extensions or {}), "people": people}


def label(conn: CalendarConnection, tenant: Tenant | None) -> str:
    if conn.owner_kind == "department" and conn.owner_name:
        return conn.owner_name.replace("_", " ").capitalize()
    if conn.owner_kind == "person" and conn.owner_name:
        return conn.owner_name
    return tenant.name if tenant is not None else "The organisation"


def listed(db: Session, tenant_id: int) -> list[CalendarConnection]:
    return list(db.scalars(select(CalendarConnection).where(CalendarConnection.tenant_id == tenant_id)
                           .order_by(CalendarConnection.id)))


def find(db: Session, tenant_id: int, connection_id: int | None) -> CalendarConnection | None:
    conn = db.get(CalendarConnection, connection_id) if connection_id is not None else None
    return conn if conn is not None and conn.tenant_id == tenant_id else None


def start(db: Session, tenant: Tenant, user: User, session_id: str, *, provider: str, owner_kind: str,
          owner_name: str | None, reconnect_id: int | None, redirect_uri: str) -> str:
    """Begin connecting a calendar: returns the address to send the browser to."""
    app = apps.get_app(db, provider)
    if app is None:
        raise ConnectError(f"{'Google' if provider == 'google' else 'Microsoft 365'} calendars aren't set up on this "
                           "server. A super admin can add them in Settings → Calendar apps.")
    hint = None
    if reconnect_id is not None:
        old = find(db, tenant.id, reconnect_id)
        if old is None:
            raise ConnectError("That calendar isn't connected any more.")
        provider, owner_kind, owner_name, hint = old.provider, old.owner_kind, old.owner_name, old.account
        if apps.get_app(db, provider) is None:
            raise ConnectError("This calendar's provider isn't set up on this server any more.")
        app = apps.get_app(db, provider)
    else:
        if owner_kind not in OWNER_KINDS:
            raise ConnectError("Choose whose calendar it is.")
        if owner_kind == "organisation":
            owner_name = None
        elif owner_name not in owners(tenant)["departments" if owner_kind == "department" else "people"]:
            raise ConnectError("Choose a department or person from the list.")
        if len(listed(db, tenant.id)) >= MAX_CALENDARS:
            raise ConnectError(f"An organisation can connect up to {MAX_CALENDARS} calendars.")
    db.execute(delete(CalendarOAuthState).where(CalendarOAuthState.expires_at < utcnow()))
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    db.add(CalendarOAuthState(state=state, tenant_id=tenant.id, user_id=user.id, session_id=session_id,
                              provider=provider, owner_kind=owner_kind, owner_name=owner_name,
                              reconnect_id=reconnect_id, code_verifier_enc=encrypt_value(verifier),
                              redirect_uri=redirect_uri, expires_at=utcnow() + timedelta(minutes=STATE_MINUTES)))
    return providers.authorize_url(provider, app.client_id, redirect_uri, state, verifier, directory=app.tenant,
                                   login_hint=hint)


async def finish(db: Session, user: User, session_id: str, state: str, code: str | None,
                 error: str | None) -> CalendarConnection:
    """Complete a sign-in begun by start(). The state is used up whatever happens. Commits."""
    pending = db.get(CalendarOAuthState, state) if state else None
    if pending is None or pending.user_id != user.id or pending.session_id != session_id:
        raise ConnectError("This sign-in link isn't valid. Start connecting the calendar again.")
    db.delete(pending)
    db.commit()
    if pending.expires_at < utcnow():
        raise ConnectError("The sign-in took too long. Start connecting the calendar again.")
    scope = resolve_scope(db, user, pending.tenant_id)  # still a member there, with the right to do this
    scope.require(Cap.APPOINTMENTS_MANAGE)
    provider = pending.provider
    if error or not code:
        raise ConnectError("The calendar wasn't connected: access wasn't given." if error == "access_denied"
                           else "The calendar wasn't connected. Try again.")
    app = apps.get_app(db, provider)
    if app is None:
        raise ConnectError("This calendar provider isn't set up on this server any more.")
    try:
        tokens = await providers.exchange_code(provider, app.client_id, app.client_secret, code[:4000],
                                               pending.redirect_uri, decrypt_secret(pending.code_verifier_enc),
                                               directory=app.tenant)
        if not tokens.refresh_token:
            raise ConnectError("The calendar didn't allow offline access, so Keevah couldn't stay connected. Try again.")
        address = await providers.account(provider, tokens.access_token)
    except providers.CalendarError as exc:
        raise ConnectError(f"The calendar wasn't connected: {exc}.") from None
    conn = find(db, scope.tenant_id, pending.reconnect_id) if pending.reconnect_id else None
    if conn is None:
        conn = CalendarConnection(tenant_id=scope.tenant_id, provider=provider, owner_kind=pending.owner_kind,
                                  owner_name=pending.owner_name, created_by=user.full_name or user.email,
                                  refresh_token_enc="")
        db.add(conn)
    _store(conn, tokens)
    conn.account, conn.status, conn.last_error = address, "connected", None
    db.flush()
    audit_service.record_in(db, scope, "calendar.reconnected" if pending.reconnect_id else "calendar.connected",
                            target_type="calendar", target_id=conn.id,
                            details={"provider": provider, "label": label(conn, scope.tenant), "account": address})
    db.commit()
    return conn


def _store(conn: CalendarConnection, tokens: providers.Tokens) -> None:
    conn.access_token_enc = encrypt_value(tokens.access_token)
    conn.access_expires_at = utcnow() + timedelta(seconds=max(60, tokens.expires_in))
    if tokens.refresh_token:  # Microsoft hands out a new one each time; Google usually doesn't
        conn.refresh_token_enc = encrypt_value(tokens.refresh_token)


def needs_reconnect(db: Session, conn: CalendarConnection, why: str) -> None:
    """The connection stopped working: shown as "Reconnect" in the dashboard, audited once. Commits."""
    if conn.status != "reconnect":
        audit_service.record(db, "calendar.needs_reconnect", tenant_id=conn.tenant_id, outcome="failure",
                             target_type="calendar", target_id=conn.id,
                             details={"provider": conn.provider, "account": conn.account, "reason": why[:200]})
    conn.status, conn.last_error = "reconnect", why[:300]
    conn.access_token_enc, conn.access_expires_at = None, None
    db.commit()


async def access_token(db: Session, conn: CalendarConnection, *, force: bool = False) -> str:
    """A working access token, refreshed when it's (nearly) expired. Raises Revoked when the connection is dead."""
    if conn.status == "reconnect":
        raise providers.Revoked("this calendar needs reconnecting")
    if not force and conn.access_token_enc and conn.access_expires_at and conn.access_expires_at - EARLY_REFRESH > utcnow():
        try:
            return decrypt_secret(conn.access_token_enc)
        except InvalidToken:
            pass
    lock = _refreshing.setdefault(conn.id, asyncio.Lock())
    async with lock:
        db.refresh(conn)  # another request may have refreshed it while this one waited
        if conn.status == "reconnect":
            raise providers.Revoked("this calendar needs reconnecting")
        if not force and conn.access_token_enc and conn.access_expires_at and \
                conn.access_expires_at - EARLY_REFRESH > utcnow():
            return decrypt_secret(conn.access_token_enc)
        app = apps.get_app(db, conn.provider)
        if app is None:
            raise providers.CalendarError("the calendar app isn't set up on this server")
        try:
            refresh_token = decrypt_secret(conn.refresh_token_enc)
        except InvalidToken:
            needs_reconnect(db, conn, "Its sign-in can't be read on this server")
            raise providers.Revoked("this calendar needs reconnecting") from None
        try:
            tokens = await providers.refresh(conn.provider, app.client_id, app.client_secret, refresh_token,
                                             directory=app.tenant)
        except providers.Revoked as exc:
            needs_reconnect(db, conn, str(exc))
            raise
        _store(conn, tokens)
        db.commit()
        return tokens.access_token


async def call(db: Session, conn: CalendarConnection, fn: Callable[[str], Awaitable[T]]) -> T:
    """Runs fn(access_token); when the token is refused, once more with a new one. Refused again: needs reconnecting."""
    try:
        return await fn(await access_token(db, conn))
    except providers.Unauthorized:
        pass
    try:
        return await fn(await access_token(db, conn, force=True))
    except providers.Unauthorized as exc:
        needs_reconnect(db, conn, str(exc))
        raise providers.Revoked(str(exc)) from None


async def disconnect(db: Session, conn: CalendarConnection) -> None:
    """Revokes what it can at the provider (best effort) and forgets the tokens. The caller audits and commits."""
    try:
        await providers.revoke(conn.provider, decrypt_secret(conn.refresh_token_enc))
    except InvalidToken:
        pass
    db.delete(conn)
