"""Send a command to a call in progress, through the telephony service's control port (telephony/control.py).

The telephony service is a separate process; this is the dashboard's one way to reach a live call. Loopback only, with
the same shared secret as /internal. Returns the service's result word, or "unreachable" / "timeout" / "failed".
"""
import asyncio
import json
import logging

from backend.config import settings

log = logging.getLogger(__name__)

CONNECT_TIMEOUT = 3.0
# On top of the ring time: Keeva finishing her sentence, the answer reaching the dialplan, the bridge.
EXTRA_SECONDS = 30


MEETING_WAIT_SECONDS = 20
# Keeva joining the room as the note-taker: her leg and her Live session have to come up (telephony/meetings.py).
MEETING_NOTES_WAIT_SECONDS = 60
# Adding someone rings their phone for ring_seconds, and may first have to ring the host's own phone as well.
MEETING_ADD_EXTRA_SECONDS = 120


async def send(command: dict, *, wait_seconds: float) -> str:
    """Send one command (the secret is added here) and wait up to wait_seconds for the service's result word."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", settings.telephony_control_port), CONNECT_TIMEOUT)
    except (OSError, TimeoutError):
        log.warning("Couldn't reach the telephony service's control port %s", settings.telephony_control_port)
        return "unreachable"
    try:
        writer.write(json.dumps({"secret": settings.internal_api_secret, **command}).encode() + b"\n")
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), wait_seconds)
        result = json.loads(line).get("result")
        return result if isinstance(result, str) and result else "failed"
    except TimeoutError:
        log.warning("Call %s: no answer from the telephony service to %s", command.get("call_uuid"),
                    command.get("action"))
        return "timeout"
    except (OSError, ValueError, AttributeError):
        return "failed"
    finally:
        writer.close()


async def put_through(call_uuid: str, extension: str, *, by: str, reason: str, ring_seconds: int) -> str:
    return await send({"action": "put_through", "call_uuid": call_uuid, "extension": extension, "by": by,
                       "reason": reason}, wait_seconds=ring_seconds + EXTRA_SECONDS)


async def meeting_add(call_uuid: str, *, by: str, user_id: int, host_extension: str | None, target: dict,
                      ring_seconds: int, notes: bool = False) -> str:
    return await send({"action": "meeting_add", "call_uuid": call_uuid, "by": by, "user_id": user_id,
                       "host_extension": host_extension, "target": target, "notes": notes},
                      wait_seconds=2 * ring_seconds + MEETING_ADD_EXTRA_SECONDS)


async def meeting_drop(call_uuid: str, person_id: str, *, by: str, user_id: int) -> str:
    return await send({"action": "meeting_drop", "call_uuid": call_uuid, "person_id": person_id, "by": by,
                       "user_id": user_id}, wait_seconds=MEETING_WAIT_SECONDS)


async def meeting_end(call_uuid: str, *, by: str) -> str:
    return await send({"action": "meeting_end", "call_uuid": call_uuid, "by": by},
                      wait_seconds=MEETING_WAIT_SECONDS)


async def meeting_notes(call_uuid: str, on: bool, *, by: str) -> str:
    """Keeva takes notes ("started", "already", "off", "unavailable") or stops ("stopped", "not_found")."""
    return await send({"action": "meeting_notes", "call_uuid": call_uuid, "on": on, "by": by},
                      wait_seconds=MEETING_NOTES_WAIT_SECONDS if on else MEETING_WAIT_SECONDS)
