"""The organisation's look as CSS, rendered on the server (#22 part 2).

A line-by-line port of lookFrom, sidebarTokens, block, fontOf and lookCss in frontend/src/theme/branding.ts: the
same bytes, in the same order (a dict keeps insertion order as a JS object does). Shared vectors pin the two
together: `python -m backend.services.org_look > frontend/src/lib/look-vectors.json` after changing either side
(tests/test_org_look.py and frontend/src/theme/look-vectors.test.ts check them).
"""
import json
import re

from backend.schemas.branding import BrandingOut, FontFaceOut
from backend.services import branding as b
from backend.services.themes import THEMES, theme_of

# frontend/src/theme/fonts.ts FONT_FAMILY.
FONT_FAMILY: dict[str, str] = {
    "fira_sans": "Fira Sans",
    "inter": "Inter",
    "ibm_plex_sans": "IBM Plex Sans",
    "noto_sans": "Noto Sans",
    "ibm_plex_sans_arabic": "IBM Plex Sans Arabic",
    "uploaded": "Keevah Org Font",
}
# The fonts the dashboard bundles as stylesheets (FONT_SHEETS); Fira Sans is always loaded by index.css.
BUNDLED_FONTS: tuple[str, ...] = ("inter", "ibm_plex_sans", "noto_sans", "ibm_plex_sans_arabic")

_HEX = re.compile(r"#[0-9a-f]{6}", re.IGNORECASE)
# An uploaded font's file: the dashboard's route, or the public sign-in page's.
_FACE_URL = re.compile(
    r"/(?:api/branding/font/[0-9]+|o/[a-z0-9-]{1,63}/font)/(?:400|500|600|700|variable)\.[0-9a-f]{16}\.woff2")
_FACE_WEIGHT = re.compile(r"[0-9]{3}( [0-9]{3})?")


def _hex_or_none(value: str | None) -> str | None:
    return value if value and _HEX.fullmatch(value) else None


def _sidebar_tokens(sidebar: str) -> dict[str, str]:
    return {
        "sidebar": sidebar,
        "sidebar-foreground": "#fff",
        "sidebar-muted-foreground": f"color-mix(in srgb,#fff 80%,{sidebar})",
        "sidebar-accent": f"color-mix(in srgb,#000 30%,{sidebar})",
        "sidebar-accent-foreground": "#fff",
        "sidebar-border": f"color-mix(in srgb,#fff 16%,{sidebar})",
    }


def _block(theme: dict[str, str], overrides: dict[str, str]) -> dict[str, str]:
    """The theme's values, then the overrides after them, each variable once."""
    out = {name: value for name, value in theme.items() if name not in overrides}
    out.update(overrides)
    return out


def _font_of(brand: BrandingOut) -> tuple[str, list[FontFaceOut]] | None:
    if brand.font == "uploaded":
        faces = [f for f in brand.font_faces
                 if isinstance(f.url, str) and _FACE_URL.fullmatch(f.url)
                 and isinstance(f.weight, str) and _FACE_WEIGHT.fullmatch(f.weight)]
        # No usable file: Fira Sans, as the server does once the last file is removed.
        return (FONT_FAMILY["uploaded"], faces) if faces else None
    if brand.font not in BUNDLED_FONTS:
        return None  # Fira Sans, or a key this build lacks
    return FONT_FAMILY[brand.font], []


def _look_from(brand: BrandingOut | None) -> tuple[dict[str, str], dict[str, str], tuple[str, list[FontFaceOut]] | None] | None:
    if brand is None:
        return None
    theme = theme_of(brand.theme)
    own = theme is not THEMES["keevah"]
    brand_light = _hex_or_none(brand.color_light)
    brand_dark = _hex_or_none(brand.color_dark)
    sidebar = _hex_or_none(brand.color_sidebar)
    accent_light = _hex_or_none(brand.accent_light)
    accent_dark = _hex_or_none(brand.accent_dark)

    light: dict[str, str] = {}
    if brand_light:
        text = theme["light"]["primary-foreground"]
        light["primary"] = brand_light
        light["primary-foreground"] = "#fff" if text == "#ffffff" else text  # part 1 wrote white as #fff
    if accent_light:
        light["accent"] = accent_light
    if sidebar:
        light.update(_sidebar_tokens(sidebar))

    dark: dict[str, str] = {}
    if brand_dark:
        dark["primary"] = brand_dark
        dark["primary-foreground"] = theme["dark"]["primary-foreground"]
    if accent_dark:
        dark["accent"] = accent_dark

    look_light = _block(theme["light"] if own else {}, light)
    look_dark = _block(theme["dark"] if own else {}, dark)
    font = _font_of(brand)
    return (look_light, look_dark, font) if look_light or look_dark or font else None


def look_css(b: BrandingOut | None) -> str:
    """What lookCss(lookFrom(b)) gives in TypeScript, byte for byte; "" when there is nothing to paint."""
    look = _look_from(b)
    if look is None:
        return ""
    light, dark, font = look
    css = ""
    # The light block ends every declaration with ";" and the dark block not its last: part 1's exact bytes.
    light_css = "".join(f"--{k}:{v};" for k, v in light.items())
    dark_css = ";".join(f"--{k}:{v}" for k, v in dark.items())
    if light_css:
        css += f":root:not(.dark){{{light_css}}}"
    if dark_css:
        css += f":root.dark{{{dark_css}}}"
    if font:
        family, faces = font
        for f in faces:
            css += f'@font-face{{font-family:"{family}";src:url({f.url}) format("woff2");font-weight:{f.weight};font-display:swap}}'
        css += f':root{{--org-font:"{family}","Fira Sans"}}'
        if faces:
            css += "html{font-synthesis-weight:none}"
    return css


def _out(theme: str = "keevah", brand: str | None = None, sidebar: str | None = None, accent: str | None = None,
         font: str = "fira_sans", faces: list[FontFaceOut] | None = None) -> BrandingOut:
    """A BrandingOut as the server builds it from a theme, a brand, a sidebar colour and an accent."""
    side = sidebar or brand
    return BrandingOut(
        color_light=b.for_white_text(brand, theme) if brand else None,
        color_dark=b.for_dark_text(brand, theme) if brand else None,
        color_sidebar=b.for_sidebar(side, theme) if side else None,
        logo_light_url=None, logo_dark_url=None, theme=theme,
        accent_light=b.accent_light(accent, theme) if accent else None,
        accent_dark=b.accent_dark(accent, theme) if accent else None,
        font=font, font_faces=faces or [])


def vectors() -> list[dict]:
    """Shared with the dashboard's test (frontend/src/lib/look-vectors.json)."""
    uploaded = [FontFaceOut(url="/api/branding/font/7/400.0123456789abcdef.woff2", weight="400"),
                FontFaceOut(url="/api/branding/font/7/700.fedcba9876543210.woff2", weight="700")]
    cases = [
        _out("keevah", brand="#ffd200"),
        _out("sand", accent="#1a3d7c", font="inter"),
        _out("high_contrast", brand="#1a3d7c", sidebar="#00c2ff"),
        _out("emerald"),
        _out("corporate_blue", brand="#0b5394", font="uploaded", faces=uploaded),
        _out("keevah"),
        _out("slate", font="uploaded"),
    ]
    return [{"branding": c.model_dump(), "css": look_css(c)} for c in cases]


if __name__ == "__main__":
    print(json.dumps(vectors(), indent=2))
