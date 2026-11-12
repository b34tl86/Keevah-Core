"""Waiting audio (issue #27): what callers hear while they wait for someone, chosen per organisation (Settings ->
Waiting audio) and, if they like, per department.

- Hold tone (the default), built-in music (generated, telephony/hold_music.py), an upload, or silence.
- Messages every so often: typed (spoken in the receptionist's voice, recorded the way the AI notice is, into
  AI_NOTICE_DIR by key, so a new wording or voice is a new recording) or uploaded recordings, in turn.
- Uploads are converted here for phone lines: mono, 8 kHz, the volume evened out, the silence at either end trimmed,
  music made into a seamless loop. Only that is kept, as WAITING_AUDIO_DIR/<tenant id>/<sha256>.pcm, which the
  telephony service plays (telephony/waiting.py) and backups include. A file is only ever found by its key from the
  database, never by a name anyone typed.
- WAV is read here; MP3, M4A and OGG need ffmpeg on the server (the Linux installer adds it).
"""
import hashlib
import io
import logging
import shutil
import subprocess
import tempfile
import warnings
import wave
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import Tenant, WaitingAudioFile
from backend.schemas.waiting_audio import WaitingAudioSettings
from backend.services import ai_notice
from telephony.audio import ASTERISK_RATE, Resampler
from telephony.hold_music import (
    MESSAGE_PEAK,
    MESSAGE_RMS,
    MUSIC_PEAK,
    MUSIC_RMS,
    TRACKS,
    even_out,
    from_pcm,
    seamless,
    to_pcm,
    trim_silence,
)

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop

log = logging.getLogger(__name__)

MAX_BYTES = 20 * 1024 * 1024
MAX_SECONDS = 600
MESSAGE_MAX_SECONDS = 60
MIN_SECONDS = 1.0
FFMPEG_TIMEOUT = 180.0
NAME_MAX = 120
EDGE_FADE_SECONDS = 0.02  # a message starts and ends with this short fade: never a click
WAITING_TEST_SECONDS = 45  # a test call plays this long, or until the first message has played
SOURCES = ("tone", "music", "custom", "silence")
FFMPEG_FORMATS = ("mp3", "m4a", "ogg")
_LABELS = {"mp3": "MP3", "m4a": "M4A", "ogg": "OGG", "wav": "WAV"}

NOT_AUDIO = "Upload an MP3, WAV, M4A or OGG file."
TOO_BIG = "Files can be up to 20 MB."
TOO_LONG = "Use audio up to 10 minutes long."
MESSAGE_TOO_LONG = "A message can be up to a minute long."
SILENT = "This file is silent, or shorter than a second once the silence is trimmed."
UNREADABLE = "This file couldn't be read as audio. Try another file, or save it as a WAV."
NEEDS_RIGHTS = "Confirm you have the rights to use this audio on calls."
IN_USE = "This upload is in use. Choose something else for it first, then delete it."
GONE = "That upload isn't there any more. Choose another."
WRONG_KIND_MUSIC = "That upload is a message, not music. Choose music for the waiting audio."
WRONG_KIND_MESSAGE = "That upload is music, not a message. Choose a recorded message."


class UploadProblem(ValueError):
    """Why an upload can't be used, in plain words for the person who chose it."""


def no_ffmpeg(fmt: str) -> str:
    return f"This server can't convert {_LABELS.get(fmt, fmt.upper())} files yet: install ffmpeg, or upload a WAV."


# ------------------------------------------------------------------ where the files are


def folder(tenant_id: int) -> Path:
    return Path(settings.waiting_audio_dir) / str(int(tenant_id))


def audio_path(tenant_id: int, key: str) -> Path:
    if not isinstance(key, str) or len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("Not a waiting audio key")
    return folder(tenant_id) / f"{key}.pcm"


def audio_ready(tenant_id: int, key: str) -> bool:
    try:
        path = audio_path(tenant_id, key)
        return path.is_file() and path.stat().st_size >= 320
    except (ValueError, OSError):
        return False


def read_audio(tenant_id: int, key: str) -> bytes | None:
    try:
        return audio_path(tenant_id, key).read_bytes() or None
    except (ValueError, OSError):
        return None


def ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def formats() -> list[str]:
    """The file types this server can take now."""
    return ["mp3", "wav", "m4a", "ogg"] if ffmpeg() else ["wav"]


# ------------------------------------------------------------------ converting an upload


def sniff(data: bytes) -> str | None:
    """What a file is by its content, whatever it's called: "wav", "mp3", "m4a", "ogg", or None."""
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:4] == b"OggS":
        return "ogg"
    if data[4:8] == b"ftyp":
        return "m4a"
    if data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "mp3"
    return None


def _wav_to_8k(data: bytes) -> bytes:
    """A PCM WAV file as 8 kHz 16-bit mono, read with the standard library (no ffmpeg needed)."""
    try:
        with wave.open(io.BytesIO(data)) as wav:
            channels, width, rate, count = wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()
            if not 4000 <= rate <= 192000 or width not in (1, 2, 3, 4) or not 1 <= channels <= 8:
                raise UploadProblem(UNREADABLE)
            if count / rate > MAX_SECONDS + 1:
                raise UploadProblem(TOO_LONG)
            frames = wav.readframes(count)
    except (wave.Error, EOFError):
        raise UploadProblem("This WAV file isn't plain PCM audio, which Keevah reads without ffmpeg: save it as a "
                            "16-bit WAV, or install ffmpeg on the server.") from None
    if width == 1:
        frames = audioop.bias(frames, 1, -128)  # 8-bit WAV is unsigned
    pcm = audioop.lin2lin(frames, width, 2) if width != 2 else frames
    samples = np.frombuffer(pcm[:len(pcm) - len(pcm) % (2 * channels)], "<i2")
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    mono = np.rint(samples).astype("<i2").tobytes()
    if rate == ASTERISK_RATE:
        return mono
    return Resampler(rate, ASTERISK_RATE).convert(mono + bytes(2 * rate // 50))  # 20 ms more pushes the filter out


def _ffmpeg_to_8k(data: bytes, fmt: str) -> bytes:
    tool = ffmpeg()
    if tool is None:
        raise UploadProblem(no_ffmpeg(fmt))
    with tempfile.TemporaryDirectory(prefix="keevah-waiting-") as work:
        source = Path(work) / f"upload.{fmt}"
        source.write_bytes(data)
        try:
            done = subprocess.run(
                [tool, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(source), "-t", str(MAX_SECONDS + 1),
                 "-vn", "-ac", "1", "-ar", str(ASTERISK_RATE), "-f", "s16le", "-acodec", "pcm_s16le", "pipe:1"],
                capture_output=True, timeout=FFMPEG_TIMEOUT, check=False)
        except subprocess.TimeoutExpired:
            raise UploadProblem(UNREADABLE) from None
        except OSError as exc:
            log.warning("Couldn't run ffmpeg (%s)", exc.strerror or exc)
            raise UploadProblem(no_ffmpeg(fmt)) from None
    if done.returncode != 0 or not done.stdout:
        log.info("ffmpeg couldn't read a waiting audio upload: %s", done.stderr.decode(errors="replace")[:300])
        raise UploadProblem(UNREADABLE)
    return done.stdout


@dataclass(frozen=True)
class Converted:
    pcm: bytes  # 8 kHz 16-bit mono, ready for the phone line
    key: str  # its sha256: the file's name

    @property
    def duration_ms(self) -> int:
        return len(self.pcm) * 1000 // (2 * ASTERISK_RATE)


def convert(data: bytes, kind: str) -> Converted:
    """An upload made ready for the phone line (see the module docstring), checked by its content. Raises
    UploadProblem with what to do instead. CPU work: run it in a worker thread."""
    if len(data) > MAX_BYTES:
        raise UploadProblem(TOO_BIG)
    fmt = sniff(data)
    if fmt is None:
        raise UploadProblem(NOT_AUDIO)
    pcm = _wav_to_8k(data) if fmt == "wav" else _ffmpeg_to_8k(data, fmt)
    samples = from_pcm(pcm)
    if len(samples) > (MAX_SECONDS + 0.5) * ASTERISK_RATE:
        raise UploadProblem(TOO_LONG)
    samples = trim_silence(samples)
    if len(samples) < MIN_SECONDS * ASTERISK_RATE:
        raise UploadProblem(SILENT)
    if kind == "message":
        if len(samples) > (MESSAGE_MAX_SECONDS + 0.5) * ASTERISK_RATE:
            raise UploadProblem(MESSAGE_TOO_LONG)
        samples = even_out(samples, MESSAGE_RMS, MESSAGE_PEAK)
        edge = int(EDGE_FADE_SECONDS * ASTERISK_RATE)
        ramp = np.linspace(0.0, 1.0, edge)
        samples[:edge] *= ramp
        samples[-edge:] *= ramp[::-1]
    else:
        samples = seamless(even_out(samples, MUSIC_RMS, MUSIC_PEAK))
    ready = to_pcm(samples)
    return Converted(ready, hashlib.sha256(ready).hexdigest())


def save(tenant_id: int, converted: Converted) -> None:
    """Write the converted audio into the organisation's folder (whole, never half a file)."""
    target = audio_path(tenant_id, converted.key)
    if target.is_file():
        return  # the same audio again: same key, same bytes
    ai_notice._write_whole(target, converted.pcm)


def tidy_name(filename: str | None) -> str:
    name = Path((filename or "").replace("\\", "/")).name
    name = "".join(c for c in name if c.isprintable()).strip() or "Upload"
    return name[:NAME_MAX]


def remove_file(db: Session, tenant_id: int, key: str) -> None:
    """Delete the audio file once no upload row of the organisation uses its key (the caller has deleted its row)."""
    still = db.scalar(select(WaitingAudioFile.id).where(WaitingAudioFile.tenant_id == tenant_id,
                                                         WaitingAudioFile.key == key).limit(1))
    if still is None:
        with suppress(ValueError, OSError):
            audio_path(tenant_id, key).unlink(missing_ok=True)


# ------------------------------------------------------------------ the setting


def normalise(value) -> dict | None:
    """The setting in one spelling, as saved: None (the hold tone, no messages, nothing per department) for nothing
    chosen. A value that isn't one (saved before a rule changed) comes back as it is."""
    if value is None:
        return None
    if isinstance(value, WaitingAudioSettings):
        model = value
    else:
        try:
            model = WaitingAudioSettings.model_validate(value, strict=False)
        except ValidationError:
            return value
    dumped = model.model_dump()
    return None if dumped == WaitingAudioSettings().model_dump() else dumped


def parse(value) -> WaitingAudioSettings:
    """The saved setting; the default (the hold tone) when there's none or it can't be read."""
    if not value:
        return WaitingAudioSettings()
    try:
        return WaitingAudioSettings.model_validate(value, strict=False)
    except ValidationError:
        log.warning("An organisation's waiting audio setting can't be read; its callers hear the hold tone")
        return WaitingAudioSettings()


def used_file_ids(value) -> set[int]:
    chosen = parse(value)
    ids = {m.file_id for m in chosen.default.messages if m.file_id is not None}
    if chosen.default.file_id is not None:
        ids.add(chosen.default.file_id)
    ids |= {d.file_id for d in chosen.departments.values() if d.file_id is not None}
    return ids


def problem(db: Session, tenant: Tenant, value) -> str | None:
    """Why this setting can't be saved for `tenant`, in plain words; None when it can."""
    if value is None:
        return None
    chosen = parse(value)
    files = {f.id: f for f in db.scalars(select(WaitingAudioFile).where(WaitingAudioFile.tenant_id == tenant.id))}
    for name in chosen.departments:
        if name not in (tenant.department_extensions or {}):
            return f"There's no department called {name}."
    for audio in (chosen.default, *chosen.departments.values()):
        if audio.file_id is not None:
            found = files.get(audio.file_id)
            if found is None:
                return GONE
            if found.kind != "music":
                return WRONG_KIND_MUSIC
    for message in chosen.default.messages:
        if message.file_id is not None:
            found = files.get(message.file_id)
            if found is None:
                return GONE
            if found.kind != "message":
                return WRONG_KIND_MESSAGE
    return None


def without_departments(value, departments: dict) -> dict | None:
    """The setting with departments that no longer exist (renamed or removed) taken out."""
    if not value or not isinstance(value, dict) or not isinstance(value.get("departments"), dict):
        return value
    kept = {name: choice for name, choice in value["departments"].items() if name in (departments or {})}
    return normalise({**value, "departments": kept}) if kept != value["departments"] else value


def summary(value) -> dict:
    """What an audit line keeps of the setting: the choice (never the typed messages' words in full)."""
    chosen = parse(value)

    def audio(a) -> str:
        return {"music": f"music:{a.track}", "custom": f"upload:{a.file_id}"}.get(a.source, a.source)

    return {
        "default": audio(chosen.default),
        "messages": len(chosen.default.messages),
        "message_every": chosen.default.message_every if chosen.default.messages else None,
        "departments": {name: audio(d) for name, d in sorted(chosen.departments.items())},
    }


# ------------------------------------------------------------------ spoken messages


def spoken(tenant: Tenant, live_model: str) -> list[ai_notice.Notice]:
    """The organisation's typed messages as recordings to make, in its receptionist's voice."""
    voice = tenant.ai_voice or ai_notice.DEFAULT_VOICE
    return [ai_notice.Notice(m.text, voice, live_model) for m in parse(tenant.waiting_audio).default.messages
            if m.text]


def unrecorded(tenant: Tenant, live_model: str) -> list[str]:
    return [n.text for n in spoken(tenant, live_model) if not ai_notice.audio_ready(n.key)]


async def record(notices: Iterable[ai_notice.Notice]) -> None:
    await ai_notice.ensure_all(list(notices))


# ------------------------------------------------------------------ for the telephony service


def telephony_config(db: Session, tenant: Tenant, live_model: str) -> dict:
    """The setting resolved for calls (telephony/waiting.py): keys instead of ids, each department's messages
    filled in. Anything missing is still sent as chosen: the telephony service falls back to the hold tone."""
    chosen = parse(tenant.waiting_audio)
    files = {f.id: f for f in db.scalars(select(WaitingAudioFile).where(WaitingAudioFile.tenant_id == tenant.id))}
    voice = tenant.ai_voice or ai_notice.DEFAULT_VOICE

    def key_of(file_id: int | None) -> str | None:
        found = files.get(file_id) if file_id is not None else None
        return found.key if found is not None else None

    messages = []
    for m in chosen.default.messages:
        if m.text:
            messages.append({"spoken": ai_notice.key(m.text, voice, live_model)})
        elif (key := key_of(m.file_id)) is not None:
            messages.append({"upload": key})

    def resolve(audio, with_messages: bool) -> dict:
        return {"source": audio.source, "track": audio.track, "file": key_of(audio.file_id),
                "messages": messages if with_messages else [], "every": chosen.default.message_every}

    return {"default": resolve(chosen.default, True),
            "departments": {name: resolve(d, d.messages) for name, d in chosen.departments.items()}}


def test_seconds(tenant: Tenant, department: str | None) -> int:
    """How long a test call plays: long enough to hear the first message when there is one."""
    chosen = parse(tenant.waiting_audio)
    choice = chosen.departments.get(department) if department else None
    has_messages = bool(chosen.default.messages) and (choice is None or choice.messages)
    every = chosen.default.message_every if has_messages else 0
    return max(WAITING_TEST_SECONDS, every + 20) if has_messages else WAITING_TEST_SECONDS


# ------------------------------------------------------------------ System health

NAMED = 5


def check(db: Session):
    """Each active organisation's chosen uploads are on disk, and its typed messages are recorded. Calls whose audio
    can't play hear the hold tone instead (a message is left out)."""
    from backend.services import ai_models
    from backend.services.system_status import Check

    from backend.services import asterisk_config, transfer_audio

    name, label = "waiting_audio", "Waiting audio"
    active = list(db.scalars(select(Tenant).where(Tenant.is_active.is_(True)).order_by(Tenant.name, Tenant.id)))
    tenants = [t for t in active if t.waiting_audio]
    # The files Asterisk plays on cold transfers, press 0 and the fallback (transfer_audio.py). Without one, Asterisk
    # plays its own music on hold to the organisation's transferred callers.
    problems = [f"{t.name}: the waiting audio for transfers couldn't be written, so transferred callers hear the "
                f"phone system's own music" for t in active
                if transfer_audio.enabled() and asterisk_config.is_wired(t) and transfer_audio.missing(t)]
    if not tenants and not problems:
        return Check(name, label, "ok", "Every organisation uses the hold tone")
    model = ai_models.get_models(db).live_model
    for tenant in tenants:
        chosen = parse(tenant.waiting_audio)
        files = {f.id: f for f in db.scalars(select(WaitingAudioFile).where(WaitingAudioFile.tenant_id == tenant.id))}
        wanted = [a.file_id for a in (chosen.default, *chosen.departments.values()) if a.file_id is not None]
        wanted += [m.file_id for m in chosen.default.messages if m.file_id is not None]
        missing = [i for i in wanted if i not in files or not audio_ready(tenant.id, files[i].key)]
        if missing:
            problems.append(f"{tenant.name}: an upload can't be played, so callers hear the hold tone")
        elif unrecorded(tenant, model):
            problems.append(f"{tenant.name}: a typed message isn't recorded yet, so it's left out")
    if not problems:
        return Check(name, label, "ok", f"Ready for {len(tenants)} organisation{'s' if len(tenants) != 1 else ''}")
    detail = "; ".join(problems[:NAMED])
    if len(problems) > NAMED:
        detail += f"; and {len(problems) - NAMED} more"
    return Check(name, label, "warning", detail)


def remove_organisation(tenant_id: int) -> None:
    """Delete an organisation's waiting audio files (it's being removed)."""
    if not settings.waiting_audio_dir.strip():
        return
    target = folder(tenant_id)
    if target.is_dir() and not target.is_symlink():
        try:
            shutil.rmtree(target)
        except OSError as exc:
            log.warning("Couldn't delete a removed organisation's waiting audio in %s (%s)", target,
                        exc.strerror or exc)

