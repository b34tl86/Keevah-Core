"""Asterisk AudioSocket wire protocol: 1-byte kind, 2-byte big-endian length, payload.

Audio frames carry signed-linear 16-bit 8 kHz mono PCM in both directions.
"""
import asyncio
import struct
import uuid

KIND_HANGUP = 0x00
KIND_UUID = 0x01
KIND_DTMF = 0x03
KIND_AUDIO = 0x10
KIND_ERROR = 0xFF

_HEADER = struct.Struct(">BH")


def encode_frame(kind: int, payload: bytes = b"") -> bytes:
    return _HEADER.pack(kind, len(payload)) + payload


async def read_frame(reader: asyncio.StreamReader) -> tuple[int, bytes] | None:
    """Next (kind, payload), or None when the connection closed (including mid-frame)."""
    try:
        header = await reader.readexactly(_HEADER.size)
        kind, length = _HEADER.unpack(header)
        payload = await reader.readexactly(length) if length else b""
    except (asyncio.IncompleteReadError, ConnectionError):
        return None
    return kind, payload


def parse_uuid(payload: bytes) -> str:
    return str(uuid.UUID(bytes=payload))
