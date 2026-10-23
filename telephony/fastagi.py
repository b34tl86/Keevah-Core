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
_SAFE_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.:@+\-]{0,200}$")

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


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, register: Registrar) -> None:
    try:
        env = await _read_env(reader)
        if urlparse(env.get("agi_request", "")).path == HEALTH_PATH:
            variables = {"KEEVAH_HEALTH": "ok"}  # liveness probe from the backend; not a call
        else:
            try:
                variables = await register(env)
            except Exception:
                log.exception("FastAGI registration failed; leaving call to the dialplan fallback")
                variables = {}
        for name, value in variables.items():
            # Values go into an AGI command line: refuse anything that could break out of it.
            if not _SAFE_NAME.match(name) or not _SAFE_VALUE.match(value):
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


async def serve_fastagi(host: str, port: int, register: Registrar) -> asyncio.Server:
    return await asyncio.start_server(lambda r, w: _handle(r, w, register), host, port)
