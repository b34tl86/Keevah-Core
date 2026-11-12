"""Google Calendar and Microsoft Graph, with plain httpx: sign-in (authorization code with PKCE), tokens, busy times
and events. Nothing here touches the database; connections.py keeps the tokens.

Datetimes in and out are naive UTC, like the rest of the backend. Tests swap `transport` for an httpx.MockTransport.
"""
import base64
import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote, urlencode

import httpx

transport: httpx.AsyncBaseTransport | None = None  # tests: httpx.MockTransport
TIMEOUT = 10.0
MAX_PAGES = 10

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
GOOGLE_API = "https://www.googleapis.com/calendar/v3"
GOOGLE_SCOPES = "https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.readonly"
MS_LOGIN = "https://login.microsoftonline.com"
MS_GRAPH = "https://graph.microsoft.com/v1.0"
MS_SCOPES = "offline_access Calendars.ReadWrite"


class CalendarError(Exception):
    """The calendar couldn't be reached or refused the request; trying again later may work."""


class Revoked(CalendarError):
    """The connection no longer works (access removed, password changed, token expired): it needs reconnecting."""


class Unauthorized(CalendarError):
    """The access token was refused: get a new one and try once more."""


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str | None
    expires_in: int


@dataclass(frozen=True)
class Event:
    title: str
    description: str
    start: datetime  # naive UTC
    end: datetime
    time_zone: str  # the organisation's, so the event shows in it


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT, transport=transport)


# ------------------------------------------------------------------ PKCE and sign-in

def code_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def authorize_url(provider: str, client_id: str, redirect_uri: str, state: str, verifier: str, *,
                  directory: str = "common", login_hint: str | None = None) -> str:
    params = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "state": state,
              "code_challenge": code_challenge(verifier), "code_challenge_method": "S256"}
    if login_hint:
        params["login_hint"] = login_hint
    if provider == "google":
        # offline + consent: Google hands out a refresh token every time, so a reconnect always gets a fresh one.
        params |= {"scope": GOOGLE_SCOPES, "access_type": "offline", "prompt": "consent",
                   "include_granted_scopes": "true"}
        return f"{GOOGLE_AUTH}?{urlencode(params)}"
    params |= {"scope": MS_SCOPES, "response_mode": "query", "prompt": "select_account"}
    return f"{MS_LOGIN}/{quote(directory, safe='')}/oauth2/v2.0/authorize?{urlencode(params)}"


def _token_url(provider: str, directory: str) -> str:
    return GOOGLE_TOKEN if provider == "google" else f"{MS_LOGIN}/{quote(directory, safe='')}/oauth2/v2.0/token"


async def _token_request(provider: str, directory: str, form: dict) -> Tokens:
    try:
        async with client() as http:
            resp = await http.post(_token_url(provider, directory), data=form,
                                   headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise CalendarError(f"couldn't reach {_name(provider)} ({type(exc).__name__})") from None
    body = _json(resp)
    if resp.status_code != 200:
        error = str(body.get("error") or "") if isinstance(body, dict) else ""
        if error == "invalid_grant":
            raise Revoked(f"{_name(provider)} no longer accepts this connection")
        if error in ("invalid_client", "unauthorized_client"):
            raise CalendarError(f"{_name(provider)} refused this server's app: check Settings → Calendar apps")
        raise CalendarError(f"{_name(provider)} refused the sign-in ({error or resp.status_code})")
    if not isinstance(body, dict) or not body.get("access_token"):
        raise CalendarError(f"{_name(provider)} gave no access token")
    return Tokens(str(body["access_token"]), body.get("refresh_token") or None, int(body.get("expires_in") or 3600))


async def exchange_code(provider: str, client_id: str, client_secret: str, code: str, redirect_uri: str,
                        verifier: str, *, directory: str = "common") -> Tokens:
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri, "client_id": client_id,
            "client_secret": client_secret, "code_verifier": verifier}
    if provider == "microsoft":
        form["scope"] = MS_SCOPES
    return await _token_request(provider, directory, form)


async def refresh(provider: str, client_id: str, client_secret: str, refresh_token: str, *,
                  directory: str = "common") -> Tokens:
    form = {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id,
            "client_secret": client_secret}
    if provider == "microsoft":
        form["scope"] = MS_SCOPES
    return await _token_request(provider, directory, form)


async def revoke(provider: str, token: str) -> None:
    """Best effort, on disconnect. Microsoft has no per-token revocation for apps; people remove access there."""
    if provider != "google":
        return
    try:
        async with client() as http:
            await http.post(GOOGLE_REVOKE, data={"token": token})
    except httpx.HTTPError:
        pass


# ------------------------------------------------------------------ calendar calls

def _name(provider: str) -> str:
    return "Google" if provider == "google" else "Microsoft"


def _json(resp: httpx.Response):
    try:
        return resp.json()
    except ValueError:
        return None


async def _call(provider: str, access: str, method: str, url: str, *, ok=(200, 201, 204), **kw) -> httpx.Response:
    headers = {"Authorization": f"Bearer {access}", "Accept": "application/json", **kw.pop("headers", {})}
    try:
        async with client() as http:
            resp = await http.request(method, url, headers=headers, **kw)
    except httpx.HTTPError as exc:
        raise CalendarError(f"couldn't reach {_name(provider)} ({type(exc).__name__})") from None
    if resp.status_code == 401:
        raise Unauthorized(f"{_name(provider)} refused the access token")
    if resp.status_code not in ok:
        raise CalendarError(f"{_name(provider)} answered HTTP {resp.status_code}")
    return resp


def _base(provider: str, calendar_id: str) -> str:
    if provider == "google":
        return f"{GOOGLE_API}/calendars/{quote(calendar_id, safe='')}"
    return f"{MS_GRAPH}/me/calendar" if calendar_id == "primary" else f"{MS_GRAPH}/me/calendars/{quote(calendar_id, safe='')}"


async def account(provider: str, access: str) -> str | None:
    """The connected account's address, to show which calendar it is."""
    if provider == "google":
        body = _json(await _call(provider, access, "GET", f"{GOOGLE_API}/calendars/primary"))
        return str(body.get("id"))[:254] if isinstance(body, dict) and body.get("id") else None
    body = _json(await _call(provider, access, "GET", f"{MS_GRAPH}/me/calendar"))
    owner = body.get("owner") if isinstance(body, dict) else None
    return str(owner.get("address"))[:254] if isinstance(owner, dict) and owner.get("address") else None


_FRACTION = re.compile(r"(\.\d{6})\d+")


def parse_time(value: str) -> datetime:
    """An RFC 3339 time (Google) or Graph's dateTime in UTC, as naive UTC."""
    moment = datetime.fromisoformat(_FRACTION.sub(r"\1", value.replace("Z", "+00:00")))
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment


def _iso(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat() + "Z"


async def busy(provider: str, access: str, calendar_id: str, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """The calendar's busy times between start and end."""
    if provider == "google":
        body = _json(await _call(provider, access, "POST", f"{GOOGLE_API}/freeBusy", json={
            "timeMin": _iso(start), "timeMax": _iso(end), "items": [{"id": calendar_id}]}))
        calendars = body.get("calendars") if isinstance(body, dict) else None
        found = (calendars or {}).get(calendar_id) or (next(iter(calendars.values()), None) if calendars else None)
        if not isinstance(found, dict) or found.get("errors"):
            raise CalendarError("Google couldn't say when the calendar is free")
        return [(parse_time(b["start"]), parse_time(b["end"])) for b in found.get("busy") or []]
    url = f"{_base(provider, calendar_id)}/calendarView"
    params: dict | None = {"startDateTime": _iso(start), "endDateTime": _iso(end),
                           "$select": "start,end,showAs,isCancelled", "$top": "250"}
    periods = []
    for _ in range(MAX_PAGES):
        body = _json(await _call(provider, access, "GET", url, params=params,
                                 headers={"Prefer": 'outlook.timezone="UTC"'}))
        if not isinstance(body, dict):
            raise CalendarError("Microsoft couldn't say when the calendar is free")
        for item in body.get("value") or []:
            if item.get("isCancelled") or item.get("showAs") in ("free", "workingElsewhere"):
                continue
            periods.append((parse_time(item["start"]["dateTime"]), parse_time(item["end"]["dateTime"])))
        url, params = body.get("@odata.nextLink"), None
        if not url:
            break
    return periods


def google_event_id(key: str) -> str:
    """Google lets the client choose an event's id (base32hex): the same booking always makes the same id, so a retry
    can never make a second event."""
    return base64.b32hexencode(hashlib.sha256(key.encode()).digest()).decode().rstrip("=").lower()


def _times(provider: str, event: Event) -> dict:
    if provider == "google":
        return {"start": {"dateTime": _iso(event.start), "timeZone": event.time_zone},
                "end": {"dateTime": _iso(event.end), "timeZone": event.time_zone}}
    fmt = "%Y-%m-%dT%H:%M:%S"
    return {"start": {"dateTime": event.start.strftime(fmt), "timeZone": "UTC"},
            "end": {"dateTime": event.end.strftime(fmt), "timeZone": "UTC"}}


async def create_event(provider: str, access: str, calendar_id: str, event: Event, key: str) -> str:
    """Creates the event and returns its id. `key` makes it idempotent: Google's own event id, Graph's transactionId."""
    if provider == "google":
        event_id = google_event_id(key)
        body = {"id": event_id, "summary": event.title, "description": event.description, **_times(provider, event)}
        await _call(provider, access, "POST", f"{_base(provider, calendar_id)}/events", json=body, ok=(200, 201, 409))
        return event_id  # 409: made by an earlier try of this same booking
    body = {"subject": event.title, "body": {"contentType": "text", "content": event.description},
            "transactionId": hashlib.sha256(key.encode()).hexdigest()[:40], **_times(provider, event)}
    resp = await _call(provider, access, "POST", f"{_base(provider, calendar_id)}/events", json=body)
    made = _json(resp)
    if not isinstance(made, dict) or not made.get("id"):
        raise CalendarError("Microsoft didn't say which event it made")
    return str(made["id"])


def _event_url(provider: str, calendar_id: str, event_id: str) -> str:
    if provider == "google":
        return f"{_base(provider, calendar_id)}/events/{quote(event_id, safe='')}"
    return f"{MS_GRAPH}/me/events/{quote(event_id, safe='')}"


async def move_event(provider: str, access: str, calendar_id: str, event_id: str, event: Event) -> None:
    await _call(provider, access, "PATCH", _event_url(provider, calendar_id, event_id),
                json={**_times(provider, event), **({"description": event.description} if provider == "google"
                                                    else {"body": {"contentType": "text", "content": event.description}})})


async def delete_event(provider: str, access: str, calendar_id: str, event_id: str) -> None:
    """Gone already (deleted by hand) counts as done."""
    await _call(provider, access, "DELETE", _event_url(provider, calendar_id, event_id), ok=(200, 204, 404, 410))
