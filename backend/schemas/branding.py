"""Branding per organisation (#22): what the settings page reads and saves, and what /auth/me carries."""
from pydantic import BaseModel, ConfigDict, field_validator

from backend.services import branding
from backend.services.themes import FONT_KEYS, THEME_KEYS

FOOTER_MAX = 200
BAD_COLOUR = "Use a colour like #1a73e8."
BAD_THEME = "Choose one of the listed themes."
BAD_FONT = "Choose one of the listed typefaces."
BAD_FOOTER = f"The footer is one line of plain text, up to {FOOTER_MAX} characters."
WELCOME_MAX = 120
BAD_WELCOME = f"The welcome line is one line of plain text, up to {WELCOME_MAX} characters."
# Bidirectional embeddings, overrides and isolates: they can reorder how the line reads in an email.
BIDI_CONTROLS = frozenset("‪‫‬‭‮⁦⁧⁨⁩")


class BrandingIn(BaseModel):
    """`brand_color` and `email_footer` are always sent: a blank or missing one clears it (part 1's rule). The theme,
    accent, sidebar and font change only when present in the body (`model_fields_set`), so a dashboard tab still
    running the older code doesn't reset them on its next save."""
    model_config = ConfigDict(extra="forbid")

    brand_color: str | None = None
    email_footer: str | None = None
    theme: str | None = None  # a key of THEME_KEYS; null is refused
    accent_color: str | None = None  # blank clears
    sidebar_color: str | None = None  # blank clears
    font: str | None = None  # a key of FONT_KEYS; null is refused
    signin_welcome: str | None = None  # blank clears; changed only when sent

    @field_validator("brand_color", "accent_color", "sidebar_color")
    @classmethod
    def _colour(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        try:
            return branding.normalise(value)
        except ValueError:
            raise ValueError(BAD_COLOUR) from None

    @field_validator("theme")
    @classmethod
    def _theme(cls, value: str | None) -> str:
        if value not in THEME_KEYS:  # also refuses an explicit null
            raise ValueError(BAD_THEME)
        return value

    @field_validator("font")
    @classmethod
    def _font(cls, value: str | None) -> str:
        if value not in FONT_KEYS:
            raise ValueError(BAD_FONT)
        return value

    @field_validator("email_footer")
    @classmethod
    def _footer(cls, value: str | None) -> str | None:
        return _one_line(value, FOOTER_MAX, BAD_FOOTER)

    @field_validator("signin_welcome")
    @classmethod
    def _welcome(cls, value: str | None) -> str | None:
        return _one_line(value, WELCOME_MAX, BAD_WELCOME)


def _one_line(value: str | None, limit: int, message: str) -> str | None:
    """Plain text on one line: no control, line-separator or bidi characters, at most `limit` once trimmed; blank is None."""
    if value is None:
        return None
    if any(ord(c) < 32 or 127 <= ord(c) < 160 or c in "\u2028\u2029" or c in BIDI_CONTROLS for c in value):
        raise ValueError(message)  # control characters, newlines included
    value = value.strip()
    if len(value) > limit:
        raise ValueError(message)
    return value or None


class FontFileOut(BaseModel):
    """An uploaded font file (task 4 fills the list)."""
    slot: str
    bytes: int
    weight: str
    url: str


class FontFaceOut(BaseModel):
    """One @font-face the dashboard loads: the file's URL and its weight ("400", or "300 700" for a variable font)."""
    url: str
    weight: str


class BrandingSettingsOut(BaseModel):
    allowed: bool
    brand_color: str | None
    color_light: str | None  # the colour as the light theme uses it (readable under white text)
    color_dark: str | None  # and as the dark theme uses it (readable under dark text)
    color_sidebar: str | None  # and as the light theme's sidebar uses it (white text at 7:1)
    email_footer: str | None
    logo_light_url: str | None
    logo_dark_url: str | None
    theme: str
    accent_color: str | None
    sidebar_color: str | None
    accent_light: str | None  # the accent as the light theme uses it (readable under the theme's accent text)
    accent_dark: str | None
    font: str
    fonts: list[FontFileOut]
    fonts_total_bytes: int
    signin_welcome: str | None
    signin_path: str | None  # /o/<short name>, None when the subdomain can't be one
    signin_url: str | None  # that on PUBLIC_BASE_URL, None when it isn't set


class BrandingOut(BaseModel):
    """What the dashboard applies. None on /auth/me when branding isn't allowed or nothing is set."""
    color_light: str | None
    color_dark: str | None
    color_sidebar: str | None
    logo_light_url: str | None
    logo_dark_url: str | None
    theme: str
    accent_light: str | None
    accent_dark: str | None
    font: str
    font_faces: list[FontFaceOut]
