"""Call recording (#32): the rules for switching it on.

Recording needs the AI notice to tell callers the call is recorded (the default wording says only "transcribed", so
the organisation rewords it first), and this server needs ffmpeg to turn the call's audio into a file.
"""
import base64
import binascii
import secrets
import struct
from contextlib import suppress
from pathlib import Path

from cryptography.fernet import InvalidToken

from backend.config import settings
from backend.services import ai_notice
from backend.services.crypto import decrypt_bytes, encrypt_bytes

NEEDS_NOTICE = "Add that the call is recorded to the AI notice first."
KEEP_NOTICE = ("Turn off call recording before removing 'recorded' from the AI notice or switching the notice off: "
               "callers must be told while recording is on.")
NEEDS_FFMPEG = "This server can't record calls yet: install ffmpeg."


def problem(tenant, ffmpeg_present: bool) -> str | None:
    """Why `tenant` can't switch call recording on, in plain words; None when it can. The notice is judged as the
    callers hear it: the organisation's own wording, or the default when it has none, and the notice must be on."""
    if not tenant.ai_notice_enabled or not ai_notice.says_recorded(ai_notice.render(tenant)):
        return NEEDS_NOTICE
    if not ffmpeg_present:
        return NEEDS_FFMPEG
    return None


# ------------------------------------------------------------------ storing a recording

MAX_BYTES = 60 * 1024 * 1024  # a recording bigger than this is dropped; the call's record is still saved
TOO_BIG_NOTE = "too big to keep"
BAD_DATA_NOTE = "recording unreadable"
NOTE_MAX = 120
MAX_SECONDS = 86400
_HEX = frozenset("0123456789abcdef")


def folder(tenant_id: int) -> Path:
    return Path(settings.recordings_dir) / str(int(tenant_id))


def new_name() -> str:
    return secrets.token_hex(32)


def path(tenant_id: int, name: str) -> Path:
    if not isinstance(name, str) or len(name) != 64 or not _HEX.issuperset(name):
        raise ValueError("Not a recording name")
    return folder(tenant_id) / f"{name}.opus.enc"


def save(tenant_id: int, opus: bytes) -> str:
    """Keep `opus` encrypted under a new random name; written to a .part file first, so a half-written recording is
    never mistaken for a whole one."""
    name = new_name()
    target = path(tenant_id, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    try:
        part.write_bytes(encrypt_bytes(opus))
        part.replace(target)
    finally:
        with suppress(OSError):
            part.unlink()
    return name


def read(tenant_id: int, name: str) -> bytes | None:
    try:
        return decrypt_bytes(path(tenant_id, name).read_bytes())
    except (ValueError, OSError, InvalidToken):
        return None


def delete(tenant_id: int, name: str) -> None:
    with suppress(ValueError, OSError):
        path(tenant_id, name).unlink()


def used_bytes(tenant_id: int | None = None) -> int:
    root = folder(tenant_id) if tenant_id is not None else Path(settings.recordings_dir)
    try:
        return sum(p.stat().st_size for p in root.rglob("*.opus.enc"))
    except OSError:
        return 0


def decode(payload: str) -> tuple[bytes | None, str | None]:
    """The recording's bytes from the ingest payload's base64, or (None, why) when it can't be kept."""
    if len(payload) > MAX_BYTES * 4 // 3 + 8:  # judged before decoding: a huge string is never expanded
        return None, TOO_BIG_NOTE
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return None, BAD_DATA_NOTE
    if not data:
        return None, BAD_DATA_NOTE
    if len(data) > MAX_BYTES:
        return None, TOO_BIG_NOTE
    return data, None


def seconds_of(opus: bytes, fallback: int) -> int:
    """Length from the last Ogg page's granule position (48 kHz for Opus); `fallback` when it can't be read."""
    at = opus.rfind(b"OggS")
    if at >= 0 and len(opus) >= at + 14:
        granule = struct.unpack_from("<q", opus, at + 6)[0]
        seconds = round(granule / 48000) if granule > 0 else 0
        if 0 < seconds <= MAX_SECONDS:  # the granule is the sender's word: an absurd one is not believed
            return seconds
    return fallback


def block(log) -> dict | None:
    """What the call's detail says about its recording; None when nothing was recorded or said about it."""
    if log.recording_name:
        return {"state": "recorded", "seconds": log.recording_seconds, "reason": log.recording_note}
    if log.recording_note:
        return {"state": "not_recorded", "seconds": None, "reason": log.recording_note}
    return None
