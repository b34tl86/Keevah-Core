"""Voice samples for the Reception settings voice picker, spoken by Gemini in each catalogue voice."""
import asyncio
import io
import logging
import wave
from pathlib import Path

from backend.config import settings
from backend.services import gemini_key
from backend.voice_catalog import VOICES

log = logging.getLogger(__name__)

SAMPLE_TEXT = "Thank you for calling. How can I help you today?"
SAMPLE_VERSION = "v2"  # bump when the text or synthesis changes, so old samples are never served
# Samples per model and version: a different model, or a fix like v2 (earlier samples were all spoken in
# the default voice), never reuses old files.
CACHE_DIR = Path("data/voice_previews")
_locks: dict[str, asyncio.Lock] = {}


class PreviewUnavailable(Exception):
    """Gemini couldn't speak the sample right now (busy, retired model, network)."""


def pcm_to_wav(pcm_data: bytes, sample_rate: int = 24000) -> bytes:
    """Pack 16-bit mono PCM into a WAV file."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_data)
    return buf.getvalue()


async def _synthesize(voice: str, model: str) -> bytes:
    from telephony.gemini_audio_bridge import gemini_connector, synthesize_announcement

    return await synthesize_announcement(gemini_connector(gemini_key.current()), model,
                                         SAMPLE_TEXT, timeout=15, voice=voice)


def _cache_file(voice: str, model: str) -> Path:
    return CACHE_DIR / SAMPLE_VERSION / model / f"{voice}.wav"


async def get_voice_preview(voice: str, model: str | None = None) -> bytes:
    """WAV sample of `voice`: from the cache, or spoken by Gemini once and cached.

    Raises ValueError for a voice outside the catalogue and PreviewUnavailable when Gemini fails;
    a failure is never cached, so the next request tries again.
    """
    if voice not in VOICES:
        raise ValueError(f"Unknown voice '{voice}'")
    model = model or settings.gemini_live_model  # samples come from the model calls use, so they sound the same
    cache_file = _cache_file(voice, model)
    async with _locks.setdefault(voice, asyncio.Lock()):  # concurrent first requests synthesize once
        if cache_file.is_file():
            return cache_file.read_bytes()
        try:
            pcm = await _synthesize(voice, model)
        except Exception as exc:  # busy, retired model, network: the caller gets a clear 503
            log.warning("Voice sample for %s failed: %s", voice, type(exc).__name__)
            raise PreviewUnavailable(voice) from exc
        if not pcm:
            raise PreviewUnavailable(voice)
        wav = pcm_to_wav(pcm)
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_bytes(wav)
        except OSError:
            log.warning("Couldn't cache the voice sample for %s", voice)
        return wav


async def say_text(text: str, voice: str, model: str) -> bytes:
    """WAV of Keeva saying exactly `text` in `voice`. Nothing is cached: names are free text.
    Raises PreviewUnavailable when there is no key or Gemini fails."""
    from telephony.gemini_audio_bridge import gemini_connector, synthesize_announcement

    try:
        key = gemini_key.current()
        if not key:
            raise PreviewUnavailable(voice)
        pcm = await synthesize_announcement(gemini_connector(key), model, text, timeout=15, voice=voice)
    except PreviewUnavailable:
        raise
    except Exception as exc:
        log.warning("Saying a name failed: %s", type(exc).__name__)
        raise PreviewUnavailable(voice) from exc
    if not pcm:
        raise PreviewUnavailable(voice)
    return pcm_to_wav(pcm)
