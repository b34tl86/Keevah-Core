"""Small asyncio Asterisk Manager Interface (AMI) client.

Used for call control on the local Asterisk (warm-transfer redirects) and for
checking a tenant's Grandstream / Yeastar PBX credentials.
"""
import asyncio
import ipaddress
import itertools
import socket

BANNER_MARKER = "call manager"


class AmiError(Exception):
    pass


class AmiAuthError(AmiError):
    pass


class AmiProtocolError(AmiError):
    pass


class AmiClient:
    _login_events = "off"  # the event classes the Login asks for; a listener overrides it

    def __init__(self, host: str, port: int, username: str, secret: str, timeout: float = 5.0) -> None:
        self.host, self.port = host, port
        self.username, self.secret = username, secret
        self.timeout = timeout
        self._ids = itertools.count(1)
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def __aenter__(self) -> "AmiClient":
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), self.timeout
        )
        try:
            banner = (await asyncio.wait_for(self._reader.readline(), self.timeout)).decode("utf-8", "replace")
            if BANNER_MARKER not in banner.lower():
                raise AmiProtocolError("not an AMI service")
            try:
                await self.action("Login", Username=self.username, Secret=self.secret, Events=self._login_events)
            except AmiProtocolError:
                raise
            except AmiError as exc:
                raise AmiAuthError("Authentication failed") from exc
        except BaseException:
            await self._close()
            raise
        return self

    async def __aexit__(self, *_exc) -> None:
        try:
            await asyncio.wait_for(self.action("Logoff"), 2.0)
        except Exception:
            pass
        await self._close()

    async def _close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except (ConnectionError, OSError):
                pass
            self._writer = None

    async def _send(self, name: str, fields: dict[str, str]) -> str:
        action_id = f"ng-{next(self._ids)}"
        message = {"Action": name, "ActionID": action_id, **{k: str(v) for k, v in fields.items()}}
        if any(c in k or c in v for k, v in message.items() for c in "\r\n"):
            raise AmiError("AMI header values may not contain line breaks")
        self._writer.write(("".join(f"{k}: {v}\r\n" for k, v in message.items()) + "\r\n").encode())
        await self._writer.drain()
        return action_id

    async def action(self, name: str, *, _timeout: float | None = None, **fields: str) -> dict[str, str]:
        """Send an action and wait for its reply. `_timeout` overrides the client timeout (e.g. a ringing Originate)."""
        timeout = self.timeout if _timeout is None else _timeout
        action_id = await self._send(name, fields)

        while True:
            reply = await asyncio.wait_for(self._read_message(), timeout)
            if reply is None:
                raise AmiError("AMI connection closed")
            if reply.get("ActionID") != action_id or "Response" not in reply:
                continue  # unsolicited event or someone else's reply
            if reply["Response"].lower() in ("success", "goodbye", "follows"):
                return reply
            raise AmiError(reply.get("Message", f"{name} failed"))

    async def action_list(self, name: str, *, _timeout: float | None = None, **fields: str) -> list[dict[str, str]]:
        """Send an action whose reply is an event list (PJSIPShowEndpoint, PJSIPShowRegistrationsOutbound, ...) and
        return its events, in order, up to the closing one marked "EventList: Complete" (not included). Other
        actions' events are skipped; a refused action raises AmiError with Asterisk's message, a list that never
        completes raises TimeoutError, and a connection closed mid-list raises AmiError.

        Events can carry secrets in plain text: AuthDetail (sent with PJSIPShowEndpoint and
        PJSIPShowRegistrationsOutbound) includes the auth's Password and OauthSecret. Read the fields you need and
        never log, store or return whole events."""
        timeout = self.timeout if _timeout is None else _timeout
        action_id = await self._send(name, fields)
        events: list[dict[str, str]] = []
        while True:
            message = await asyncio.wait_for(self._read_message(), timeout)
            if message is None:
                raise AmiError("AMI connection closed")
            if message.get("ActionID") != action_id:
                continue
            if "Response" in message:
                if message["Response"].lower() not in ("success", "follows"):
                    raise AmiError(message.get("Message", f"{name} failed"))
            elif message.get("EventList", "").lower() != "complete":
                events.append(message)
            if message.get("EventList", "").lower() == "complete":
                return events

    async def _read_message(self) -> dict[str, str] | None:
        message: dict[str, str] = {}
        while True:
            raw = await self._reader.readline()
            if not raw:
                return None
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if not line:
                if message:
                    return message
                continue
            key, _, value = line.partition(":")
            message[key.strip()] = value.strip()


def _is_blocked_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast


def is_blocked_target(host: str) -> bool:
    """True for addresses a tenant must never make the server connect to (loopback, metadata, ...)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    return any(_is_blocked_ip(info[4][0]) for info in infos)


async def check_ami(host: str, port: int, username: str, secret: str, *,
                    timeout: float = 5.0, allow_loopback: bool = False) -> tuple[bool, str]:
    """Log in and ping. Messages are generic on purpose: never echo what a remote service said."""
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
        async with AmiClient(addresses[0], port, username, secret, timeout) as ami:
            await ami.action("Ping")
    except AmiAuthError:
        return False, "Authentication failed"
    except AmiProtocolError:
        return False, "The service at this address is not an Asterisk Manager Interface"
    except TimeoutError:
        return False, "Timed out connecting to the PBX"
    except AmiError:
        return False, "The PBX rejected the request"
    except OSError:
        return False, "Could not connect to the PBX (connection refused or unreachable)"
    return True, "Connected and authenticated"
