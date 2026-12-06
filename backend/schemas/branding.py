"""Branding per organisation (#22): what the settings page reads and saves, and what /auth/me carries."""
from pydantic import BaseModel, ConfigDict, field_validator

from backend.services import branding

FOOTER_MAX = 200
BAD_COLOUR = "Use a colour like #1a73e8."
BAD_FOOTER = f"The footer is one line of plain text, up to {FOOTER_MAX} characters."
# Bidirectional embeddings, overrides and isolates: they can reorder how the line reads in an email.
BIDI_CONTROLS = frozenset("‪‫‬‭‮⁦⁧⁨⁩")


class BrandingIn(BaseModel):
    """Both fields are always sent: a blank or missing one clears it."""
    model_config = ConfigDict(extra="forbid")

    brand_color: str | None = None
    email_footer: str | None = None

    @field_validator("brand_color")
    @classmethod
    def _colour(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        try:
            return branding.normalise(value)
        except ValueError:
            raise ValueError(BAD_COLOUR) from None

    @field_validator("email_footer")
    @classmethod
    def _footer(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if any(ord(c) < 32 or 127 <= ord(c) < 160 or c in "  " or c in BIDI_CONTROLS for c in value):
            raise ValueError(BAD_FOOTER)  # control characters, newlines included
        value = value.strip()
        if len(value) > FOOTER_MAX:
            raise ValueError(BAD_FOOTER)
        return value or None


class BrandingSettingsOut(BaseModel):
    allowed: bool
    brand_color: str | None
    color_light: str | None  # the colour as the light theme uses it (readable under white text)
    color_dark: str | None  # and as the dark theme uses it (readable under dark text)
    color_sidebar: str | None  # and as the light theme's sidebar uses it (white text at 7:1)
    email_footer: str | None
    logo_light_url: str | None
    logo_dark_url: str | None


class BrandingOut(BaseModel):
    """What the dashboard applies. None on /auth/me when branding isn't allowed or nothing is set."""
    color_light: str | None
    color_dark: str | None
    color_sidebar: str | None
    logo_light_url: str | None
    logo_dark_url: str | None
