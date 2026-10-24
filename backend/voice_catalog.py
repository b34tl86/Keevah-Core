"""The Gemini prebuilt voices offered in Reception settings: the one list the API, validation and previews share.

Tones are Google's own one-word descriptions. Gender is how the voice is pitched (measured: the male
voices sit around 115-155 Hz, the female ones around 190-240 Hz), so admins can pick a mix.
"""
from typing import Literal

VOICES: dict[str, dict[str, str]] = {
    "Aoede": {"gender": "Female", "tone": "Breezy", "description": "Relaxed and easy-going; a friendly all-rounder."},
    "Kore": {"gender": "Female", "tone": "Firm", "description": "Clear and assured; sounds composed and in control."},
    "Leda": {"gender": "Female", "tone": "Youthful", "description": "Bright and young-sounding; light and energetic."},
    "Sulafat": {"gender": "Female", "tone": "Warm", "description": "Warm and reassuring; good for a caring welcome."},
    "Despina": {"gender": "Female", "tone": "Smooth", "description": "Smooth and polished; calm, even delivery."},
    "Charon": {"gender": "Male", "tone": "Informative", "description": "Deep and measured; sounds knowledgeable."},
    "Fenrir": {"gender": "Male", "tone": "Excitable", "description": "Lively and animated; plenty of energy."},
    "Puck": {"gender": "Male", "tone": "Upbeat", "description": "Cheerful and positive; quick and friendly."},
    "Achird": {"gender": "Male", "tone": "Friendly", "description": "Approachable and kind; a natural host."},
    "Algieba": {"gender": "Male", "tone": "Smooth", "description": "Smooth and steady; relaxed and professional."},
}
DEFAULT_VOICE = "Aoede"

VoiceName = Literal[*VOICES]  # type: ignore[valid-type]  # one Literal value per catalogue voice


def catalogue() -> list[dict[str, str]]:
    return [{"id": voice_id, "name": voice_id, **info} for voice_id, info in VOICES.items()]
