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


async def put_through(call_uuid: str, extension: str, *, by: str, reason: str, ring_seconds: int) -> str:
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", settings.telephony_control_port), CONNECT_TIMEOUT)
    except (OSError, TimeoutError):
        log.warning("Couldn't reach the telephony service's control port %s", settings.telephony_control_port)
        return "unreachable"
    command = {"secret": settings.internal_api_secret, "action": "put_through", "call_uuid": call_uuid,
               "extension": extension, "by": by, "reason": reason}
    try:
        writer.write(json.dumps(command).encode() + b"\n")
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), ring_seconds + EXTRA_SECONDS)
        result = json.loads(line).get("result")
        return result if isinstance(result, str) and result else "failed"
    except TimeoutError:
        log.warning("Call %s: no answer from the telephony service about putting it through", call_uuid)
        return "timeout"
    except (OSError, ValueError, AttributeError):
        return "failed"
    finally:
        writer.close()
