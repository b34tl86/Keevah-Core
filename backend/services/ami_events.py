"""Reading a phone system's call records (AMI `Cdr` events) and picking out the outbound calls.

Written against a real capture from a Yeastar S-Series (`Asterisk Call Manager/2.8.0`, `Events: cdr`). The parser's
rules, in order:

1. `Event` must be `Cdr`, ignoring case.
2. A call is outbound when `UserField` is `Outbound` (ignoring case and spaces). With no `UserField`, it is outbound
   when the destination channel is on a trunk (`trunk-` in `DestinationChannel`). Any other `UserField`
   (`Inbound`, `Internal`) is not an outbound call.
3. `Source` is the colleague's extension: digits only, 1 to 15 of them, and either one of the organisation's staff
   extensions, or `extension_length` digits long (or, with no length set, 1 to 6 digits).
4. `Destination` is the number as dialled. An outside-line prefix in front of a local number (`9` + `0501234140`) is
   taken off, once, when the digits after it start with `0`. The rest is normalised with the organisation's country
   code, and must be a real outside number, not the extension.
5. `answered` is `Disposition == ANSWERED`.
6. `StartTime` carries no zone: it is the phone system's local time, read in the organisation's time zone (UTC when it
   has none) and returned as naive UTC.
7. `UniqueID` (cut to 64 characters) is the call's id.

Nothing else from the record is kept.
"""
import asyncio
import contextlib
import socket
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Self

from backend.services.ami_service import (
    BANNER_MARKER,
    AmiAuthError,
    AmiClient,
    AmiError,
    AmiProtocolError,
    _is_blocked_ip,
)
from backend.services.local_time import zone
from backend.services.phone_numbers import e164
from telephony.staff_calls import digits

if TYPE_CHECKING:
    from backend.models import Tenant

SIGN_IN_REFUSED = "Keevah couldn't sign in to the phone system's manager connection"
_START_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
_MAX_CALL_ID = 64
_DEFAULT_EXTENSION_DIGITS = range(1, 7)


class AmiConnectionLost(AmiError):
    """The manager connection closed, or stopped answering Pings."""


class MalformedCdr(ValueError):
    """An outbound call record without a usable id or start time."""


@dataclass(frozen=True)
class OutboundRules:
    country_code: str
    time_zone: str
    strip_prefixes: tuple[str, ...]  # longest first
    extension_length: int | None
    staff_extensions: frozenset[str]

    @classmethod
    def of(cls, tenant: "Tenant") -> "OutboundRules":
        prefixes = {digits(p) for p in [tenant.outside_line_prefix, *(tenant.staff_strip_prefixes or [])]}
        prefixes.discard("")
        extensions = {digits(p.get("extension")) for p in tenant.staff_directory or [] if isinstance(p, dict)}
        extensions.discard("")
        return cls(
            country_code=tenant.country_code,
            time_zone=tenant.time_zone,
            strip_prefixes=tuple(sorted(prefixes, key=lambda p: (-len(p), p))),
            extension_length=tenant.staff_extension_length,
            staff_extensions=frozenset(extensions),
        )


@dataclass(frozen=True)
class OutboundRecord:
    pbx_call_id: str
    extension: str
    number_e164: str
    started_at: datetime  # naive UTC
    answered: bool


def _is_outbound(event: dict[str, str]) -> bool:
    user_field = (event.get("UserField") or "").strip().lower()
    if user_field:
        return user_field == "outbound"
    return "trunk-" in (event.get("DestinationChannel") or "").lower()


def _is_extension(extension: str, rules: OutboundRules) -> bool:
    if not (1 <= len(extension) <= 15 and extension.isascii() and extension.isdigit()):
        return False
    if extension in rules.staff_extensions:
        return True
    if rules.extension_length is not None:
        return len(extension) == rules.extension_length
    return len(extension) in _DEFAULT_EXTENSION_DIGITS


def _outside_number(destination: str, rules: OutboundRules) -> str | None:
    dialled = digits(destination)
    for prefix in rules.strip_prefixes:
        if dialled.startswith(prefix) and dialled[len(prefix):].startswith("0"):
            dialled = dialled[len(prefix):]
            break
    return e164(dialled, rules.country_code)


def _start_time_utc(text: str, time_zone: str | None) -> datetime:
    try:
        local = datetime.strptime((text or "").strip(), _START_TIME_FORMAT)
    except ValueError as exc:
        raise MalformedCdr("unreadable StartTime") from exc
    return local.replace(tzinfo=zone(time_zone or "UTC")).astimezone(UTC).replace(tzinfo=None)


def parse_cdr(event: dict[str, str], rules: OutboundRules) -> OutboundRecord | None:
    """The outbound call a `Cdr` event describes, None for anything else, MalformedCdr for an outbound call that
    can't be stored."""
    if (event.get("Event") or "").strip().lower() != "cdr" or not _is_outbound(event):
        return None
    extension = digits(event.get("Source"))
    if not _is_extension(extension, rules):
        return None
    number = _outside_number(event.get("Destination") or "", rules)
    if number is None or number[1:] == extension:
        return None
    call_id = (event.get("UniqueID") or "").strip()[:_MAX_CALL_ID]
    if not call_id:
        raise MalformedCdr("no UniqueID")
    return OutboundRecord(
        pbx_call_id=call_id,
        extension=extension,
        number_e164=number,
        started_at=_start_time_utc(event.get("StartTime") or "", rules.time_zone),
        answered=(event.get("Disposition") or "").strip().upper() == "ANSWERED",
    )


class AmiEventReader(AmiClient):
    """An AMI connection that only listens: logs in with `Events: cdr`, Pings to notice a dead link, and hands back
    each event. `next_event` raises AmiConnectionLost when the link closes or `missed_pings` Pings in a row go
    unanswered."""

    def __init__(self, host: str, port: int, username: str, secret: str, *, timeout: float = 5.0,
                 ping_every: float = 60.0, missed_pings: int = 2) -> None:
        super().__init__(host, port, username, secret, timeout)
        self.ping_every, self.missed_pings = ping_every, missed_pings
        self._pending_pings: set[str] = set()
        self._missed = 0
        self._lost = False
        self._ping_task: asyncio.Task | None = None

    async def __aenter__(self) -> Self:
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), self.timeout
        )
        try:
            banner = (await asyncio.wait_for(self._reader.readline(), self.timeout)).decode("utf-8", "replace")
            if BANNER_MARKER not in banner.lower():
                raise AmiProtocolError("not an AMI service")
            try:
                await self.action("Login", Username=self.username, Secret=self.secret, Events="cdr")
            except AmiProtocolError:
                raise
            except AmiError as exc:
                raise AmiAuthError("Authentication failed") from exc
        except BaseException:
            await self._close()
            raise
        self._ping_task = asyncio.create_task(self._ping_loop())
        return self

    async def __aexit__(self, *_exc) -> None:
        if self._ping_task is not None:
            self._ping_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._ping_task
            self._ping_task = None
        await super().__aexit__(*_exc)

    async def _ping_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self.ping_every)
                if self._pending_pings:
                    self._missed += 1
                    if self._missed >= self.missed_pings:
                        self._lose()
                        return
                self._pending_pings.add(await self._send("Ping", {}))
        except (AmiError, OSError):
            self._lose()

    def _lose(self) -> None:
        self._lost = True
        if self._writer is not None:
            self._writer.close()  # wakes a reader blocked in next_event

    async def next_event(self) -> dict[str, str]:
        while True:
            if self._lost:
                raise AmiConnectionLost("the phone system stopped answering")
            try:
                message = await self._read_message()
            except (ConnectionError, OSError) as exc:
                raise AmiConnectionLost("the connection to the phone system failed") from exc
            if message is None:
                raise AmiConnectionLost("the phone system closed the connection")
            if "Response" in message and message.get("ActionID") in self._pending_pings:
                self._pending_pings.clear()
                self._missed = 0
            elif "Event" in message:
                return message


async def check_cdr_login(host: str, port: int, username: str, secret: str, *,
                          timeout: float = 5.0, allow_loopback: bool = False) -> tuple[bool, str]:
    """Log in once with `Events: cdr`, then log off. Messages are generic on purpose, like check_ami's."""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False, "Host name could not be resolved"
    addresses = [info[4][0] for info in infos]
    if not allow_loopback and any(_is_blocked_ip(a) for a in addresses):
        return False, "This address is not allowed for PBX connections"
    try:
        # Connect to the address we just vetted, so DNS can't change underneath us.
        async with AmiEventReader(addresses[0], port, username, secret, timeout=timeout):
            pass
    except AmiAuthError:
        return False, SIGN_IN_REFUSED
    except AmiProtocolError:
        return False, "The service at this address is not an Asterisk Manager Interface"
    except TimeoutError:
        return False, "Timed out connecting to the PBX"
    except AmiError:
        return False, "The PBX rejected the request"
    except OSError:
        return False, "Could not connect to the PBX (connection refused or unreachable)"
    return True, "Connected and authenticated"
