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
_PERSON_ID = re.compile(r"^[0-9a-f]{8}$")
_NUMBER = re.compile(r"^\+[0-9]{8,15}$")
TARGET_KINDS = frozenset({"staff", "department", "outside"})
OK_RESULTS = frozenset({"put_through", "added", "dropped", "ended", "started", "already", "stopped"})

# A validated command -> result word
Handler = Callable[[dict], Awaitable[str]]


def _by(data: dict) -> str | None:
    by = data.get("by")
    if not isinstance(by, str):
        return None
    by = " ".join(by.split())
    return by if by and len(by) <= 80 else None


def _call_uuid(data: dict) -> str | None:
    call_uuid = data.get("call_uuid")
    return call_uuid if isinstance(call_uuid, str) and _UUID.match(call_uuid) else None


def _user_id(data: dict) -> int | None:
    user_id = data.get("user_id")
    return user_id if type(user_id) is int and user_id > 0 else None


def _put_through(data: dict) -> dict | None:
    call_uuid, extension, by, reason = _call_uuid(data), data.get("extension"), _by(data), data.get("reason")
    if not call_uuid or not by or not isinstance(extension, str) or not _EXTENSION.match(extension) \
            or reason not in REASONS:
        return None
    return {"action": "put_through", "call_uuid": call_uuid, "extension": extension, "by": by, "reason": reason}


def _target(target: object) -> dict | None:
    if not isinstance(target, dict):
        return None
    kind, dial, label, number = target.get("kind"), target.get("dial"), target.get("label"), target.get("number")
    if kind not in TARGET_KINDS or not isinstance(dial, str) or not _EXTENSION.match(dial) \
            or not isinstance(label, str) or len(label) > 80:
        return None
    clean = {"kind": kind, "dial": dial, "label": label}
    if kind == "outside":
        if not isinstance(number, str) or not _NUMBER.match(number):
            return None
        clean["number"] = number
    elif number is not None:
        return None
    return clean


def _meeting_add(data: dict) -> dict | None:
    call_uuid, by, user_id, target = _call_uuid(data), _by(data), _user_id(data), _target(data.get("target"))
    host, notes = data.get("host_extension"), data.get("notes", False)
    if not call_uuid or not by or not user_id or not target or not isinstance(notes, bool) \
            or not (host is None or (isinstance(host, str) and _EXTENSION.match(host))):
        return None
    return {"action": "meeting_add", "call_uuid": call_uuid, "by": by, "user_id": user_id,
            "host_extension": host, "target": target, "notes": notes}


def _meeting_drop(data: dict) -> dict | None:
    call_uuid, by, user_id, person_id = _call_uuid(data), _by(data), _user_id(data), data.get("person_id")
    if not call_uuid or not by or not user_id or not isinstance(person_id, str) or not _PERSON_ID.match(person_id):
        return None
    return {"action": "meeting_drop", "call_uuid": call_uuid, "person_id": person_id, "by": by, "user_id": user_id}


def _meeting_end(data: dict) -> dict | None:
    call_uuid, by = _call_uuid(data), _by(data)
    if not call_uuid or not by:
        return None
    return {"action": "meeting_end", "call_uuid": call_uuid, "by": by}


def _meeting_notes(data: dict) -> dict | None:
    call_uuid, by, on = _call_uuid(data), _by(data), data.get("on")
    if not call_uuid or not by or not isinstance(on, bool):
        return None
    return {"action": "meeting_notes", "call_uuid": call_uuid, "on": on, "by": by}


_VALIDATORS = {"put_through": _put_through, "meeting_add": _meeting_add, "meeting_drop": _meeting_drop,
               "meeting_end": _meeting_end, "meeting_notes": _meeting_notes}


def parse_command(raw: bytes, secret: str) -> tuple[dict | None, str | None]:
    """(command, None) for a valid command, or (None, the error word to answer with)."""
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
    action = data.get("action")
    validate = _VALIDATORS.get(action) if isinstance(action, str) else None
    command = validate(data) if validate else None
    return (command, None) if command else (None, "bad_request")


async def serve_control(port: int, secret: str, handlers: dict[str, Handler], host: str = HOST) -> asyncio.Server:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        result = "bad_request"
        try:
            raw = await asyncio.wait_for(reader.readline(), READ_TIMEOUT)
            command, error = parse_command(raw.strip(), secret)
            if error:
                if error == "forbidden":
                    log.warning("Refused a control command with a wrong or missing secret")
                result = error
            elif command["action"] in handlers:
                result = await handlers[command["action"]](command)
        except (TimeoutError, ValueError, OSError):
            result = "bad_request"
        except Exception:
            log.exception("Control command failed")
            result = "failed"
        try:
            writer.write(json.dumps({"ok": result.partition(":")[0] in OK_RESULTS, "result": result}).encode() + b"\n")
            await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()

    return await asyncio.start_server(handle, host, port, limit=MAX_LINE * 2)
