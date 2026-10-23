import io
import math
from pathlib import Path
import struct
import wave
import logging

from backend.config import settings

log = logging.getLogger(__name__)

SUPPORTED_VOICES = {
    "Aoede": {
        "id": "Aoede",
        "name": "Aoede",
        "gender": "Female",
        "tone": "Warm & Natural",
        "description": "Clear, friendly and professional; our recommended default for general reception.",
    },
    "Charon": {
        "id": "Charon",
        "name": "Charon",
        "gender": "Male",
        "tone": "Calm & Authoritative",
        "description": "Steady and executive; ideal for corporate, financial, and legal services.",
    },
    "Fenrir": {
        "id": "Fenrir",
        "name": "Fenrir",
        "gender": "Male",
        "tone": "Deep & Grounded",
        "description": "Resonant and confident; well-suited for industrial and enterprise firms.",
    },
    "Kore": {
        "id": "Kore",
        "name": "Kore",
        "gender": "Female",
        "tone": "Approachable & Casual",
        "description": "Upbeat and conversational; great for creative, medical, and boutique offices.",
    },
    "Puck": {
        "id": "Puck",
        "name": "Puck",
        "gender": "Male",
        "tone": "Crisp & Energetic",
        "description": "Fast-paced and lively; excellent for modern tech and fast-response teams.",
    },
}

CACHE_DIR = Path("data/voice_previews")
SAMPLE_TEXT = "Hello! Thank you for calling. How may I direct your call today?"


def pcm_to_wav(pcm_data: bytes, sample_rate: int = 24000) -> bytes:
    """Pack 16-bit mono PCM into a standard WAV header."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_data)
    return buf.getvalue()


def generate_fallback_wav(voice_name: str, sample_rate: int = 24000, duration_seconds: float = 1.2) -> bytes:
    """Generate a pleasant melodic chime as fallback when Gemini API is offline or key is mock."""
    num_samples = int(sample_rate * duration_seconds)
    pcm = bytearray()
    # Different frequency per voice so they sound distinguishable
    freq_map = {
        "Aoede": 523.25,   # C5
        "Charon": 329.63,  # E4
        "Fenrir": 261.63,  # C4
        "Kore": 587.33,    # D5
        "Puck": 392.00,    # G4
    }
    base_freq = freq_map.get(voice_name, 440.0)

    for i in range(num_samples):
        t = i / sample_rate
        env = math.exp(-2.5 * t)
        sample = int(12000 * env * (0.7 * math.sin(2 * math.pi * base_freq * t) + 0.3 * math.sin(2 * math.pi * base_freq * 1.5 * t)))
        pcm.extend(struct.pack("<h", max(-32768, min(32767, sample))))

    return pcm_to_wav(bytes(pcm), sample_rate)


async def get_voice_preview(voice_name: str) -> bytes:
    """Get the WAV audio sample for the requested voice, using cache or on-demand synthesis."""
    if voice_name not in SUPPORTED_VOICES:
        raise ValueError(f"Unknown voice '{voice_name}'. Supported: {', '.join(SUPPORTED_VOICES.keys())}")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / f"{voice_name}.wav"

    if cache_file.exists():
        try:
            return cache_file.read_bytes()
        except OSError:
            pass

    # Synthesize sample if Gemini is available
    if settings.gemini_api_key and not settings.gemini_api_key.startswith("mock"):
        try:
            from telephony.gemini_audio_bridge import gemini_connector, synthesize_announcement
            connector = gemini_connector(settings.gemini_api_key)
            # Use synthesize_announcement with the voice parameter if supported
            pcm = await synthesize_announcement(connector, settings.gemini_live_model, SAMPLE_TEXT)
            if pcm:
                wav_bytes = pcm_to_wav(pcm, 24000)
                cache_file.write_bytes(wav_bytes)
                return wav_bytes
        except Exception as exc:
            log.warning("Could not synthesize voice preview via Gemini Live (%s); using fallback chime", exc)

    fallback = generate_fallback_wav(voice_name)
    try:
        cache_file.write_bytes(fallback)
    except OSError:
        pass
    return fallback

