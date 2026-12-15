"""Minimal FastAGI server: Asterisk connects, sends its AGI environment, we set channel variables."""
import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from urllib.parse import urlparse

log = logging.getLogger(__name__)

MAX_ENV_LINES = 200
READ_TIMEOUT = 5.0
HEALTH_PATH = "/health"
# After AudioSocket() returns, the dialplan asks whether the AI ended the call on purpose (see call_ended).
ENDED_PATH = "/ended"
# A warm transfer's colleague leg ([keevah-consult]): its AudioSocket UUID, then whether to Bridge the caller in.
CONSULT_PATH = "/consult"
CONSULT_RESULT_PATH = "/consult-result"
# A leg joining a meeting's room: the notice it hears first, when notes are on (#57).
MEETING_NOTICE_PATH = "/meeting-notice"
_SAFE_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.:@+\-]{0,200}$")
# A test call's one-off token: Keevah's Originate puts it in KEEVAH_TEST on the channel it rings.
TEST_TOKEN_KEY = "keevah_test"
_GET_VARIABLE_SET = re.compile(r"200 result=1 \((.*)\)")
_TEST_TOKEN = re.compile(r"[A-Za-z0-9_\-]{20,128}")
HANGUP = "_hangup"  # a registrar returning this key gets the call hung up instead of any variables set

# AGI environment -> channel variables to set
Registrar = Callable[[dict[str, str]], Awaitable[dict[str, str]]]


def parse_agi_env(lines: list[str]) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in lines:
        if not line.strip():
            break
        key, sep, value = line.partition(": ")
        if sep:
            env[key.strip()] = value.strip()
    return env


async def _read_env(reader: asyncio.StreamReader) -> dict[str, str]:
    lines: list[str] = []
    for _ in range(MAX_ENV_LINES):
        raw = await asyncio.wait_for(reader.readline(), READ_TIMEOUT)
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            break
        lines.append(line)
    return parse_agi_env(lines)


async def _test_token(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> str | None:
    """The channel's KEEVAH_TEST, when it carries a test call's token. Not set, an error reply, no reply or a value
    that isn't a token all mean an ordinary call. The value is never logged."""
    try:
        writer.write(b"GET VARIABLE KEEVAH_TEST\n")  # a fixed command: nothing from the call goes into it
        await writer.drain()
        reply = (await asyncio.wait_for(reader.readline(), READ_TIMEOUT)).decode("utf-8", "replace").strip()
    except (TimeoutError, OSError):
        log.warning("FastAGI: couldn't read KEEVAH_TEST; treating it as an ordinary call")
        return None
    match = _GET_VARIABLE_SET.fullmatch(reply)
    if match is None:
        return None  # "200 result=0": not a test call
    if not _TEST_TOKEN.fullmatch(match.group(1)):
        log.warning("FastAGI: ignoring a KEEVAH_TEST value that isn't a test-call token")
        return None
    return match.group(1)


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, register: Registrar,
                  call_ended: Registrar | None = None, consult: Registrar | None = None,
                  consult_result: Registrar | None = None, meeting_notice: Registrar | None = None) -> None:
    try:
        env = await _read_env(reader)
        path = urlparse(env.get("agi_request", "")).path
        if path == HEALTH_PATH:
            variables = {"KEEVAH_HEALTH": "ok"}  # liveness probe from the backend; not a call
        elif path == ENDED_PATH:
            try:
                variables = await call_ended(env) if call_ended else {}
            except Exception:
                log.exception("FastAGI call-ended query failed; the dialplan will ring the fallback")
                variables = {}
        elif path in (CONSULT_PATH, CONSULT_RESULT_PATH):
            # The colleague's leg of a warm transfer, never a call of its own. Whatever goes wrong hangs it up, so the
            # caller is never bridged in without a yes.
            answer = consult if path == CONSULT_PATH else consult_result
            try:
                variables = await answer(env) if answer else {HANGUP: "1"}
            except Exception:
                log.exception("FastAGI %s failed; hanging up the colleague's leg", path)
                variables = {HANGUP: "1"}
        elif path == MEETING_NOTICE_PATH:
            # Never a call of its own, and never a reason to keep a leg out of the room: any failure plays nothing.
            try:
                variables = await meeting_notice(env) if meeting_notice else {}
            except Exception:
                log.exception("FastAGI /meeting-notice failed; the leg joins without the notice")
                variables = {}
        else:
            env.pop(TEST_TOKEN_KEY, None)  # only ever from the channel variable
            if token := await _test_token(reader, writer):
                env[TEST_TOKEN_KEY] = token
            try:
                variables = await register(env)
            except Exception:
                # A test call is never left to the fallback: that rings whoever the (unconfirmed) route belongs to.
                variables = {HANGUP: "1"} if token else {}
                log.exception("FastAGI registration failed; %s", "hanging up the test call" if token
                              else "leaving call to the dialplan fallback")
        if variables.get(HANGUP):
            # e.g. a test call that reached the wrong organisation: end it before the dialplan goes any further.
            writer.write(b"HANGUP\n")
            await writer.drain()
            await asyncio.wait_for(reader.readline(), READ_TIMEOUT)  # "200 result=1"
            return
        for name, value in variables.items():
            # Values go into an AGI command line: refuse anything that could break out of it.
            if not _SAFE_NAME.fullmatch(name) or not _SAFE_VALUE.fullmatch(value):  # ("$" allows a final \n)
                log.error("Refusing unsafe AGI variable %r", name)
                continue
            writer.write(f'SET VARIABLE {name} "{value}"\n'.encode())
            await writer.drain()
            await asyncio.wait_for(reader.readline(), READ_TIMEOUT)  # "200 result=1"
    except (TimeoutError, ConnectionError):
        log.warning("FastAGI client went away")
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except ConnectionError:
            pass


async def serve_fastagi(host: str, port: int, register: Registrar,
                        call_ended: Registrar | None = None, consult: Registrar | None = None,
                        consult_result: Registrar | None = None,
                        meeting_notice: Registrar | None = None) -> asyncio.Server:
    """`register` answers agi://.../session (a new call); `call_ended` answers agi://.../ended; `consult` and
    `consult_result` answer a warm transfer's agi://.../consult and agi://.../consult-result."""
    return await asyncio.start_server(lambda r, w: _handle(r, w, register, call_ended, consult, consult_result,
                                                         meeting_notice),
                                      host, port)
