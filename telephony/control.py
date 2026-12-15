"""Commands from the dashboard to a call in progress: staff sending a live call to the fallback extension (issue #16)
or taking it on their own phone (#17).

The backend and this service are separate processes, and calls only report to the backend; this is the one way back.
It listens on loopback only and checks the same shared secret as the backend's /internal routes. One JSON line in,
one JSON line out:

    {"secret": ..., "action": "put_through", "call_uuid": ..., "extension": "100", "by": "Sam Lee",
     "reason": "fallback" | "taken" | "sent"}
    {"ok": true, "result": "put_through"}   or   {"ok": false, "result": "no_answer" | "busy" | "not_found" | ...}
"""
import asyncio
import hmac
import json
import logging
import re
from collections.abc import Awaitable, Callable

log = logging.getLogger(__name__)

HOST = "127.0.0.1"
MAX_LINE = 4096
READ_TIMEOUT = 5.0
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_EXTENSION = re.compile(r"^[0-9]{1,15}$")
REASONS = frozenset({"fallback", "taken", "sent"})

# (call_uuid, extension, by, reason) -> result word
PutThrough = Callable[[str, str, str, str], Awaitable[str]]


def parse_command(raw: bytes, secret: str) -> tuple[dict | None, str | None]:
    """(command, None) for a valid put_through, or (None, the error word to answer with)."""
    if len(raw) > MAX_LINE:
        return None, "bad_request"
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None, "bad_request"
    if not isinstance(data, dict):
        return None, "bad_request"
    given = data.get("secret")
    if not secret or not isinstance(given, str) or not hmac.compare_digest(given.encode(), secret.encode()):
        return None, "forbidden"
    call_uuid, extension = data.get("call_uuid"), data.get("extension")
    by, reason = data.get("by"), data.get("reason")
    if data.get("action") != "put_through" or not isinstance(call_uuid, str) or not _UUID.match(call_uuid) \
            or not isinstance(extension, str) or not _EXTENSION.match(extension) or reason not in REASONS \
            or not isinstance(by, str) or not by.strip() or len(by) > 80:
        return None, "bad_request"
    return {"call_uuid": call_uuid, "extension": extension, "by": " ".join(by.split()), "reason": reason}, None


async def serve_control(port: int, secret: str, put_through: PutThrough, host: str = HOST) -> asyncio.Server:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        result = "bad_request"
        try:
            raw = await asyncio.wait_for(reader.readline(), READ_TIMEOUT)
            command, error = parse_command(raw.strip(), secret)
            if error:
                if error == "forbidden":
                    log.warning("Refused a control command with a wrong or missing secret")
                result = error
            else:
                result = await put_through(command["call_uuid"], command["extension"], command["by"],
                                           command["reason"])
        except (TimeoutError, ValueError, OSError):
            result = "bad_request"
        except Exception:
            log.exception("Control command failed")
            result = "failed"
        try:
            writer.write(json.dumps({"ok": result == "put_through", "result": result}).encode() + b"\n")
            await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()

    return await asyncio.start_server(handle, host, port, limit=MAX_LINE * 2)
