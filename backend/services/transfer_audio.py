"""Waiting audio on the transfers Asterisk handles itself (issue #30): cold transfers, the caller pressing 0 and the
fallback after a problem. Keevah plays the waiting audio itself only while the caller is still connected to it
(telephony/waiting.py); once the caller is handed to Asterisk, Asterisk's Dial() plays its own music on hold. So each
organisation's choice (Settings -> Waiting audio), and each department's own, is also written for Asterisk:

- a phone-ready file, <ASTERISK_CONFIG_DIR>/moh/<class>/wait.sln (8 kHz 16-bit mono, what Asterisk's format_sln
  plays), with the waiting messages in it at the set interval, as a caller on a warm transfer hears them;
- a music on hold class for it in <ASTERISK_CONFIG_DIR>/musiconhold.conf (mode=files), which Asterisk's own
  musiconhold.conf #includes.

Class names are keevah-<organisation id> and keevah-<organisation id>-<department>-<8 hex>: letters, digits and
hyphens only. Silence with no messages has no class: the caller hears ringing. Before the caller is handed over, the
telephony service sets AI_MOH_CLASS on their channel (the class, or empty for ringing), and the dialplan dials with
m(${AI_MOH_CLASS}) or r (asterisk/extensions.conf.example). Staff dialling out to an outside number always hear
ringing, as on any outgoing call.

Anything that can't be played falls back as on a warm transfer: an upload that's gone to the hold tone, a message
that isn't recorded yet is left out (written again once it is). System health says so (waiting_audio.check).
"""
import asyncio
import hashlib
import logging
import math
import os
import re
import shutil
from pathlib import Path

import numpy as np
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import Tenant
from backend.services import waiting_audio
from telephony import notice
from telephony.audio import ASTERISK_RATE, hold_tone_pcm
from telephony.hold_music import TRACKS, track_pcm
from telephony.waiting import DEFAULT_EVERY, load_upload

log = logging.getLogger(__name__)

FOLDER = "moh"
CONF_FILE = "musiconhold.conf"
AUDIO_FILE = "wait.sln"
PREFIX = "keevah-"
RING = ""  # no class: Dial() rings instead of playing music
MIN_LOOP_SECONDS = 60  # a short loop (the hold tone is 3 s) is repeated to at least this, so Asterisk restarts it less
FADE_SECONDS = 0.2  # the music fades out before each message and back in after it, as on a warm transfer
HEADER = "; Written by Keevah from the dashboard (Settings > Waiting audio). Changes here are overwritten.\n"
CLASS = re.compile(r"^keevah-[a-z0-9-]{1,72}$")
_PATH = re.compile(r"^[^\n\r;\[\]]+$")


def enabled() -> bool:
    return bool(settings.asterisk_config_dir.strip())


def folder() -> Path:
    return Path(settings.asterisk_config_dir) / FOLDER


# ------------------------------------------------------------------ class names


def class_name(tenant_id: int, department: str | None = None) -> str:
    base = f"{PREFIX}{int(tenant_id)}"
    if department is None:
        return base
    slug = re.sub(r"[^a-z0-9]+", "-", department.lower())[:24].strip("-")
    digest = hashlib.sha256(department.encode("utf-8")).hexdigest()[:8]  # two names with the same slug stay apart
    return f"{base}-{slug}-{digest}" if slug else f"{base}-{digest}"


def classes(tenant: Tenant) -> dict:
    """The organisation's class, and each department with its own choice: {"default": name, "departments": {...}}.
    RING ("") where the choice is silence with no messages."""
    chosen = waiting_audio.parse(tenant.waiting_audio)
    org_messages = bool(chosen.default.messages)

    def name(source: str, department: str | None, messages: bool) -> str:
        return RING if source == "silence" and not messages else class_name(tenant.id, department)

    return {"default": name(chosen.default.source, None, org_messages),
            "departments": {d: name(c.source, d, org_messages and c.messages)
                            for d, c in chosen.departments.items()}}


def with_classes(tenant: Tenant, config: dict) -> dict:
    """The waiting audio sent with each call (waiting_audio.telephony_config), with each choice's class added as
    "moh", for the telephony service to set on the caller's channel. Unchanged when Keevah doesn't write Asterisk's
    configuration: the dialplan's own music on hold then plays, as before."""
    if not enabled():
        return config
    names = classes(tenant)
    departments = {d: {**c, "moh": names["departments"].get(d, names["default"])}
                   for d, c in config.get("departments", {}).items()}
    return {**config, "default": {**config["default"], "moh": names["default"]}, "departments": departments}


# ------------------------------------------------------------------ the audio


def _message(message: dict, tenant_id: int) -> bytes | None:
    if "spoken" in message:
        return notice.load(message["spoken"], settings.ai_notice_dir)
    return load_upload(settings.waiting_audio_dir, tenant_id, message.get("upload"))


def loop(music: bytes | None, messages: list[bytes], every: float) -> bytes:
    """One loop of what a caller hears: `every` seconds of music (fading out), a message, in turn, the music carrying
    on where it was. No messages: the music itself, repeated to MIN_LOOP_SECONDS. No music: silence between."""
    rate = ASTERISK_RATE
    if not messages:
        if not music:
            return bytes(2 * MIN_LOOP_SECONDS * rate)
        return music * max(1, math.ceil(2 * MIN_LOOP_SECONDS * rate / len(music)))
    gap = max(1, int(every * rate))
    fade = min(int(FADE_SECONDS * rate), gap // 2)
    ramp = np.linspace(0.0, 1.0, fade)
    samples = _samples(music) if music else None
    parts, pos = [], 0
    for message in messages:
        if samples is not None and len(samples):
            part = samples[(pos + np.arange(gap)) % len(samples)].astype(np.float64)
            pos = (pos + gap) % len(samples)
        else:
            part = np.zeros(gap)
        if fade:
            part[:fade] *= ramp
            part[-fade:] *= ramp[::-1]
        parts += [np.rint(part).astype("<i2"), _samples(message)]  # messages exactly as they were made
    return np.concatenate(parts).tobytes()


def _samples(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm[:len(pcm) - len(pcm) % 2], "<i2")


def render(choice: dict, tenant_id: int) -> tuple[bytes, bool]:
    """The file for one choice (as telephony_config resolves it), and whether it fell back to the hold tone (an
    upload that can't be read). A message that can't be loaded is left out."""
    source = choice.get("source")
    fell_back = False
    music: bytes | None
    if source == "silence":
        music = None
    elif source == "music" and choice.get("track") in TRACKS:
        music = track_pcm(choice["track"])
    elif source == "custom":
        music = load_upload(settings.waiting_audio_dir, tenant_id, choice.get("file"))
        if music is None:
            music, fell_back = hold_tone_pcm(), True
    else:
        music = hold_tone_pcm()
    messages = [audio for m in choice.get("messages") or [] if isinstance(m, dict)
                and (audio := _message(m, tenant_id)) is not None]
    every = choice.get("every")
    every = float(every) if isinstance(every, (int, float)) and 10 <= every <= 600 else DEFAULT_EVERY
    return loop(music, messages, every), fell_back


def _write(path: Path, data: bytes) -> bool:
    """Whole or not at all, 640 (Asterisk's group reads it: the folder is setgid asterisk). False: already so."""
    try:
        if path.stat().st_size == len(data) and path.read_bytes() == data:
            return False
    except OSError:
        pass
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o640)
    os.replace(tmp, path)
    return True


def section(name: str, directory: Path) -> str:
    if not CLASS.fullmatch(name) or not _PATH.fullmatch(str(directory)):
        raise ValueError(f"The music on hold class {name!r} can't be written into Asterisk's configuration")
    return f"\n[{name}]\nmode=files\ndirectory={directory}\nsort=alpha\n"


def sync(db: Session, tenants: list[Tenant]) -> bool:
    """Writes each organisation's (and department's) file and class, removes classes no longer used, and returns
    whether musiconhold.conf changed (Asterisk then needs a reload; a changed file alone doesn't: Asterisk opens it
    afresh for each caller). Raises OSError when the folder can't be written."""
    from backend.services import ai_models

    root = Path(settings.asterisk_config_dir)
    moh = folder()
    moh.mkdir(mode=0o750, exist_ok=True)
    model = ai_models.get_models(db).live_model
    sections, written = [HEADER], set()
    for tenant in tenants:
        config = waiting_audio.telephony_config(db, tenant, model)
        names = classes(tenant)
        pairs = [(names["default"], config["default"])]
        pairs += [(names["departments"][d], choice) for d, choice in config["departments"].items()]
        for name, choice in pairs:
            if name == RING or name in written:
                continue
            try:
                pcm, fell_back = render(choice, tenant.id)
            except Exception:  # never no class at all: the hold tone, as a warm transfer falls back to
                log.exception("Organisation %s: the waiting audio for transfers couldn't be made; callers hear the "
                              "hold tone", tenant.id)
                pcm, fell_back = loop(hold_tone_pcm(), [], DEFAULT_EVERY), True
            if fell_back:
                log.warning("Organisation %s: an upload for its waiting audio can't be read; transferred callers hear "
                            "the hold tone", tenant.id)
            directory = moh / name
            directory.mkdir(mode=0o750, exist_ok=True)
            _write(directory / AUDIO_FILE, pcm)
            sections.append(section(name, directory))
            written.add(name)
    for entry in moh.iterdir():
        if entry.is_dir() and not entry.is_symlink() and CLASS.fullmatch(entry.name) and entry.name not in written:
            shutil.rmtree(entry, ignore_errors=True)
    return _write(root / CONF_FILE, "".join(sections).encode("utf-8"))


async def record_then_write(notices: list, bind) -> None:
    """Record typed messages (after a response), then write them into the waiting audio for transfers: until they
    are recorded, the files are written without them."""
    await waiting_audio.record(notices)
    if enabled():
        from backend.services import asterisk_config

        await asyncio.to_thread(asterisk_config.sync_with, lambda: Session(bind))


def missing(tenant: Tenant) -> bool:
    """A class this organisation's calls use has no file (it couldn't be written): System health says so."""
    if not enabled():
        return False
    names = classes(tenant)
    wanted = {names["default"], *names["departments"].values()} - {RING}
    return any(not (folder() / name / AUDIO_FILE).is_file() for name in wanted)
