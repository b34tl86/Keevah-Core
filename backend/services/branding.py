"""Brand colours kept readable, worked out in OKLCH.

A copy in TypeScript (frontend/src/lib/brand-color.ts) drives the live
preview. Keep the two in step; both are tested with the same vectors.
"""
import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import BrandLogo, Tenant
from backend.services.themes import THEMES
from backend.services.themes import ratio as theme_ratio
from backend.services.themes import theme_of

_HEX = re.compile(r"^#([0-9a-f]{3}|[0-9a-f]{6})$")
MIN_CONTRAST = 4.5
SIDEBAR_CONTRAST = 7.0  # white text on the sidebar, so its quieter text reaches 4.5:1 and the yellow marker 3:1 on it
_STEP = 0.01


def normalise(value: str) -> str:
    """Lower-case #rrggbb from #rgb or #rrggbb in any case, else ValueError."""
    text = value.strip().lower() if isinstance(value, str) else ""
    m = _HEX.match(text)
    if not m:
        raise ValueError(f"not a hex colour: {value!r}")
    h = m.group(1)
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h


def _to_rgb(hex_: str) -> tuple[float, float, float]:
    h = normalise(hex_)[1:]
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _delin(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _luminance(hex_: str) -> float:
    r, g, b = (_lin(c) for c in _to_rgb(hex_))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a_hex: str, b_hex: str) -> float:
    la, lb = _luminance(a_hex), _luminance(b_hex)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _to_oklch(hex_: str) -> tuple[float, float, float]:
    r, g, b = (_lin(c) for c in _to_rgb(hex_))
    l = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    lab_l = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    lab_a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    lab_b = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return lab_l, math.hypot(lab_a, lab_b), math.degrees(math.atan2(lab_b, lab_a)) % 360


def _linear_rgb(lightness: float, chroma: float, hue: float) -> tuple[float, float, float]:
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (
        4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
    )


def _in_gamut(rgb: tuple[float, float, float]) -> bool:
    return all(-1e-6 <= c <= 1 + 1e-6 for c in rgb)


def _to_hex(lightness: float, chroma: float, hue: float) -> str:
    """Clip to sRGB by reducing chroma (bisection), keeping lightness and hue."""
    if not _in_gamut(_linear_rgb(lightness, chroma, hue)):
        lo, hi = 0.0, chroma
        for _ in range(30):
            mid = (lo + hi) / 2
            if _in_gamut(_linear_rgb(lightness, mid, hue)):
                lo = mid
            else:
                hi = mid
        chroma = lo
    rgb = _linear_rgb(lightness, chroma, hue)
    return "#" + "".join(f"{math.floor(min(1.0, max(0.0, _delin(max(0.0, c)))) * 255 + 0.5):02x}" for c in rgb)


def _adjust(hex_: str, against: tuple[str, ...], direction: int, ratio: float = MIN_CONTRAST,
            also: Callable[[str], bool] | None = None) -> str:
    """Move the colour's OKLCH lightness (hue kept) until it reaches `ratio` against every colour in `against`, and
    `also` holds for it when given."""
    start = normalise(hex_)

    def passes(c: str) -> bool:
        return all(contrast(c, a) >= ratio for a in against) and (also is None or also(c))

    if passes(start):
        return start
    lightness, chroma, hue = _to_oklch(start)
    for _ in range(101):
        lightness = min(1.0, max(0.0, lightness + direction * _STEP))
        candidate = _to_hex(lightness, chroma, hue)
        if passes(candidate):
            return candidate
    return "#000000" if direction < 0 else "#ffffff"


def for_white_text(hex: str, theme: str = "keevah") -> str:  # noqa: A002
    """Light buttons and links: darken until the theme's primary-foreground on it, and it on the theme's background
    and card, reach the theme's ratio."""
    t = theme_of(theme)["light"]
    return _adjust(hex, (t["primary-foreground"], t["background"], t["card"]), -1, theme_ratio(theme))


def sidebar_quiet(hex_: str) -> str:
    """The sidebar's quieter text, color-mix(in srgb,#fff 80%,<sidebar>) (frontend/src/theme/branding.ts), as the
    browser mixes it, rounded half up."""
    h = normalise(hex_)
    return "#" + "".join(f"{math.floor(255 * 0.8 + int(h[i:i + 2], 16) * 0.2 + 0.5):02x}" for i in (1, 3, 5))


def for_sidebar(hex: str, theme: str = "keevah") -> str:  # noqa: A002
    """Light sidebar: darken until white text reaches 7:1 (or the theme's ratio, if higher). On a theme that asks more
    than 4.5:1 (High Contrast) the sidebar's quieter text, 80 % white over it, must reach that ratio too; at 4.5:1,
    7:1 white already gives it, so Keevah's values are part 1's."""
    ratio = theme_ratio(theme)
    quiet = (lambda c: contrast(sidebar_quiet(c), c) >= ratio) if ratio > MIN_CONTRAST else None
    return _adjust(hex, ("#ffffff",), -1, max(SIDEBAR_CONTRAST, ratio), quiet)


def for_dark_text(hex: str, theme: str = "keevah") -> str:  # noqa: A002
    """Dark mode: lighten until the theme's dark primary-foreground on it, and it on the dark background, card and
    popover, reach the theme's ratio."""
    t = theme_of(theme)["dark"]
    return _adjust(hex, (t["primary-foreground"], t["background"], t["card"], t["popover"]), 1, theme_ratio(theme))


def accent_light(hex: str, theme: str = "keevah") -> str:  # noqa: A002
    """Light accent: lighten until the theme's accent-foreground on it reaches the theme's ratio."""
    return _adjust(hex, (theme_of(theme)["light"]["accent-foreground"],), 1, theme_ratio(theme))


def accent_dark(hex: str, theme: str = "keevah") -> str:  # noqa: A002
    """Dark accent: darken until the theme's dark accent-foreground on it reaches the theme's ratio."""
    return _adjust(hex, (theme_of(theme)["dark"]["accent-foreground"],), -1, theme_ratio(theme))


def safe_hex(value: str | None) -> str | None:
    """A stored colour as #rrggbb, or None when it is missing or not a colour (a restored or hand-edited database),
    so a bad value shows Keevah's colours rather than failing /auth/me or an email."""
    if not value:
        return None
    try:
        return normalise(value)
    except ValueError:
        return None


@dataclass(frozen=True)
class Colours:
    color_light: str | None
    color_dark: str | None
    color_sidebar: str | None
    accent_light: str | None
    accent_dark: str | None


def colours(tenant: Tenant) -> Colours:
    """The organisation's colours adjusted for its theme. A stored value that isn't a colour counts as none.
    The sidebar follows the Sidebar colour, else the Brand colour."""
    theme = tenant.theme or "keevah"
    brand = safe_hex(tenant.brand_color)
    sidebar = safe_hex(tenant.sidebar_color) or brand
    accent = safe_hex(tenant.accent_color)
    return Colours(
        color_light=for_white_text(brand, theme) if brand else None,
        color_dark=for_dark_text(brand, theme) if brand else None,
        color_sidebar=for_sidebar(sidebar, theme) if sidebar else None,
        accent_light=accent_light(accent, theme) if accent else None,
        accent_dark=accent_dark(accent, theme) if accent else None)


LOGO_CID = "brand-logo"
DEFAULT_EMAIL_COLOR = "#0f172a"  # the header colour of an unbranded call email
DEFAULT_LINK_COLOR = "#1d4ed8"  # the "View in Keevah" link in an email


@dataclass(frozen=True)
class InlineImage:
    cid: str
    data: bytes
    content_type: str


@dataclass(frozen=True)
class EmailBrand:
    color: str
    footer: str | None
    logo: InlineImage | None
    logo_on_plate: bool = False  # the light-background logo, so it sits on a white plate in the dark header band
    link_color: str = DEFAULT_LINK_COLOR  # the "View in Keevah" link; Keevah's blue unless a theme sets the colour


def email_brand(db: Session, tenant: Tenant) -> EmailBrand | None:
    """What a call email shows of the organisation's branding, or None when branding isn't allowed or nothing is set.
    The colour is the light-theme one (white text on it stays readable). The header band is a dark surface, so the
    logo is the `dark` variant when there is one, else the `light` one on a white plate."""
    if not tenant.branding_allowed:
        return None
    rows = {r.variant: r for r in db.scalars(select(BrandLogo).where(BrandLogo.tenant_id == tenant.id))}
    row = rows.get("dark") or rows.get("light")
    logo = InlineImage(LOGO_CID, row.data, row.content_type) if row else None
    colour = safe_hex(tenant.brand_color)
    theme = tenant.theme if tenant.theme in THEMES else "keevah"
    themed = theme != "keevah"  # a theme without a brand colour heads emails in its own primary; the link follows
    color = for_white_text(colour, theme) if colour else (THEMES[theme]["light"]["primary"] if themed else None)
    footer = (tenant.email_footer or "").strip() or None
    if not (color or footer or logo):
        return None
    link = color if themed else DEFAULT_LINK_COLOR
    return EmailBrand(color=color or DEFAULT_EMAIL_COLOR, footer=footer, logo=logo,
                      logo_on_plate=row is not None and row.variant == "light", link_color=link)
