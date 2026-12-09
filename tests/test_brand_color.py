import math
import re

import pytest

from types import SimpleNamespace

from backend.services.branding import (
    _to_oklch, accent_dark, accent_light, colours, contrast, for_dark_text, for_sidebar, for_white_text, normalise,
    safe_hex,
)
from backend.services.themes import THEME_KEYS, THEMES, ratio

PAGE_GROUND = THEMES["keevah"]["light"]["background"]

HEX = re.compile(r"^#[0-9a-f]{6}$")


def test_dark_navy_passes_unchanged_for_white_text():
    assert for_white_text("#1a3d7c") == "#1a3d7c"


def test_yellow_darkened_for_white_text_keeps_its_hue():
    out = for_white_text("#ffd200")
    assert contrast(out, "#ffffff") >= 4.5
    d = abs(_to_oklch(out)[2] - _to_oklch("#ffd200")[2])
    assert min(d, 360 - d) <= 3


def test_navy_lightened_for_dark_text():
    assert contrast(for_dark_text("#1a3d7c"), "#14181d") >= 4.5


def test_yellow_already_passes_on_dark():
    assert for_dark_text("#ffd200") == "#ffd200"


def test_normalise_trims_whitespace():
    assert normalise("  #ABC ") == "#aabbcc"


def test_normalise():
    assert normalise("#ABC") == "#aabbcc"
    assert normalise("#AbCdEf") == "#abcdef"
    for bad in ("blue", "#12", "#ggg", "abcdef", ""):
        with pytest.raises(ValueError):
            normalise(bad)


def test_pinned_outputs():
    assert for_white_text("#ffd200") == "#846b00"
    assert for_white_text("#00c2ff") == "#00779e"
    assert for_dark_text("#1a3d7c") == "#648cd3"
    assert for_dark_text("#5b2a86") == "#a878da"
    # gamut clipping: pure green is out of range once darkened, so chroma is reduced
    assert for_white_text("#00ff00") == "#008200"


@pytest.mark.parametrize("c", ["#000000", "#ffffff", "#ff0000", "#00ff00", "#0000ff", "#ffd200"])
def test_always_valid_hex_and_readable(c):
    w, d = for_white_text(c), for_dark_text(c)
    assert HEX.match(w) and HEX.match(d)
    assert contrast(w, "#ffffff") >= 4.5
    assert contrast(d, "#14181d") >= 4.5
    assert math.isfinite(contrast(w, d))


def test_light_colour_also_reads_on_the_page_ground():
    # links and outline buttons sit on the page ground, not only under white text
    for c in ("#ffd200", "#00c2ff", "#00ff00"):
        assert contrast(for_white_text(c), PAGE_GROUND) >= 4.5


def test_sidebar_pinned_outputs():
    assert for_sidebar("#ffd200") == "#695500"
    assert for_sidebar("#00c2ff") == "#005e7e"
    assert for_sidebar("#00ff00") == "#006700"
    assert for_sidebar("#1a3d7c") == "#1a3d7c"  # already 7:1 with white


@pytest.mark.parametrize("c", ["#000000", "#ffffff", "#ff0000", "#00ff00", "#0000ff", "#ffd200"])
def test_sidebar_always_reaches_seven_to_one_and_keeps_hue(c):
    out = for_sidebar(c)
    assert HEX.match(out)
    assert contrast(out, "#ffffff") >= 7
    if c not in ("#000000", "#ffffff"):
        d = abs(_to_oklch(out)[2] - _to_oklch(c)[2])
        assert min(d, 360 - d) <= 3


def test_safe_hex_turns_a_bad_stored_colour_into_none():
    assert safe_hex("#ABC") == "#aabbcc"
    assert safe_hex(None) is None
    assert safe_hex("red;}") is None


@pytest.mark.parametrize("c", ["#1a3d7c", "#5b2a86", "#000000", "#262b33", "#ffd200"])
def test_dark_colour_reads_on_every_dark_surface(c):
    d = for_dark_text(c)
    for surface in ("#14181d", "#1c2127", "#20262d"):  # page ground, card, popover
        assert contrast(d, surface) >= 4.5


# --- readability on each theme's own surfaces (same vectors as frontend/src/lib/brand-color.test.ts) ---

# (theme, colour): (for_white_text, for_sidebar, for_dark_text, accent_light, accent_dark)
PINNED = {
    ("keevah", "#ffd200"): ("#846b00", "#695500", "#ffd200", "#ffd200", "#806800"),
    ("keevah", "#1a3d7c"): ("#1a3d7c", "#1a3d7c", "#648cd3", "#5c83c9", "#1a3d7c"),
    ("keevah", "#00c2ff"): ("#00779e", "#005e7e", "#00c2ff", "#00c2ff", "#007196"),
    ("corporate_blue", "#ffd200"): ("#876e00", "#695500", "#ffd200", "#ffd200", "#806800"),
    ("corporate_blue", "#1a3d7c"): ("#1a3d7c", "#1a3d7c", "#648cd3", "#5c83c9", "#1a3d7c"),
    ("corporate_blue", "#00c2ff"): ("#00779e", "#005e7e", "#00c2ff", "#00c2ff", "#007196"),
    ("emerald", "#ffd200"): ("#876e00", "#695500", "#ffd200", "#ffd200", "#806800"),
    ("emerald", "#1a3d7c"): ("#1a3d7c", "#1a3d7c", "#648cd3", "#5f86cc", "#1a3d7c"),
    ("emerald", "#00c2ff"): ("#00779e", "#005e7e", "#00c2ff", "#00c2ff", "#007196"),
    ("slate", "#ffd200"): ("#876e00", "#695500", "#ffd200", "#ffd200", "#7d6600"),
    ("slate", "#1a3d7c"): ("#1a3d7c", "#1a3d7c", "#6289cf", "#5980c5", "#1a3d7c"),
    ("slate", "#00c2ff"): ("#00779e", "#005e7e", "#00c2ff", "#00c2ff", "#007196"),
    ("sand", "#ffd200"): ("#846b00", "#695500", "#ffd200", "#ffd200", "#7d6600"),
    ("sand", "#1a3d7c"): ("#1a3d7c", "#1a3d7c", "#6289cf", "#5f86cc", "#1a3d7c"),
    ("sand", "#00c2ff"): ("#00779e", "#005e7e", "#00c2ff", "#00c2ff", "#007196"),
    ("high_contrast", "#ffd200"): ("#695500", "#504000", "#ffd200", "#ffd200", "#695500"),
    ("high_contrast", "#1a3d7c"): ("#1a3d7c", "#1a3d7c", "#769fe7", "#6d96dd", "#1a3d7c"),
    ("high_contrast", "#00c2ff"): ("#005e7e", "#004760", "#00c2ff", "#00c2ff", "#005e7e"),
}


@pytest.mark.parametrize("key,colour", list(PINNED))
def test_pinned_outputs_on_every_theme(key, colour):
    got = (for_white_text(colour, key), for_sidebar(colour, key), for_dark_text(colour, key),
           accent_light(colour, key), accent_dark(colour, key))
    assert got == PINNED[(key, colour)]


def test_default_theme_is_keevah():
    for c in ("#ffd200", "#1a3d7c", "#00c2ff"):
        assert for_white_text(c) == for_white_text(c, "keevah")
        assert for_sidebar(c) == for_sidebar(c, "keevah")
        assert for_dark_text(c) == for_dark_text(c, "keevah")
        assert accent_light(c) == accent_light(c, "keevah")
        assert accent_dark(c) == accent_dark(c, "keevah")


def test_high_contrast_reaches_seven_to_one():
    w = for_white_text("#1a3d7c", "high_contrast")
    assert contrast(w, "#ffffff") >= 7
    assert contrast(w, THEMES["high_contrast"]["light"]["background"]) >= 7
    assert contrast(for_dark_text("#1a3d7c", "high_contrast"), "#000000") >= 7


def test_accent_properties_on_keevah():
    a = accent_light("#1a3d7c", "keevah")
    assert contrast(a, "#16191d") >= 4.5
    d = abs(_to_oklch(a)[2] - _to_oklch("#1a3d7c")[2])
    assert min(d, 360 - d) <= 3
    assert contrast(accent_dark("#ffd200", "keevah"), "#e8ebee") >= 4.5
    assert accent_light("#eceee9", "keevah") == "#eceee9"  # already passes


@pytest.mark.parametrize("key", THEME_KEYS)
def test_every_adjuster_reaches_the_themes_ratio_on_its_surfaces(key):
    t, r = THEMES[key], ratio(key)
    for c in ("#ffd200", "#00c2ff", "#00ff00", "#1a3d7c", "#000000", "#ffffff"):
        w = for_white_text(c, key)
        assert contrast(w, "#ffffff") >= r
        assert contrast(w, t["light"]["background"]) >= r and contrast(w, t["light"]["card"]) >= r
        d = for_dark_text(c, key)
        for surface in ("background", "card", "popover", "primary-foreground"):
            assert contrast(d, t["dark"][surface]) >= r
        assert contrast(for_sidebar(c, key), "#ffffff") >= max(7, r)
        assert contrast(accent_light(c, key), t["light"]["accent-foreground"]) >= r
        assert contrast(accent_dark(c, key), t["dark"]["accent-foreground"]) >= r


def _tenant(**kw):
    base = dict(brand_color=None, sidebar_color=None, accent_color=None, theme="keevah")
    return SimpleNamespace(**{**base, **kw})


def test_colours_sidebar_uses_its_own_colour_else_follows_the_brand():
    own = colours(_tenant(brand_color="#ffd200", sidebar_color="#1a3d7c"))
    assert own.color_sidebar == for_sidebar("#1a3d7c") == "#1a3d7c"
    assert own.color_light == for_white_text("#ffd200") and own.color_dark == for_dark_text("#ffd200")
    followed = colours(_tenant(brand_color="#ffd200"))
    assert followed.color_sidebar == for_sidebar("#ffd200") == "#695500"


def test_colours_with_accent_and_theme():
    c = colours(_tenant(brand_color="#ffd200", accent_color="#1a3d7c", theme="high_contrast"))
    assert c.color_light == for_white_text("#ffd200", "high_contrast")
    assert c.accent_light == accent_light("#1a3d7c", "high_contrast")
    assert c.accent_dark == accent_dark("#1a3d7c", "high_contrast")


def test_colours_none_when_unset_or_not_a_colour():
    assert colours(_tenant()) == colours(_tenant(brand_color="red;}", sidebar_color="nope", accent_color="x"))
    assert colours(_tenant()).color_light is None and colours(_tenant()).accent_light is None
    assert colours(_tenant(sidebar_color="#1a3d7c")).color_sidebar == "#1a3d7c"


# --- the sidebar's quieter text (#22 review): 80 % white over the sidebar, at the theme's ratio ---

SIDEBAR_HC_FFD200 = "#504000"  # pinned in frontend/src/lib/brand-color.test.ts too
SIDEBAR_HC_E11D48 = "#830023"

# A spread of brand and sidebar colours: the 4×4×4 cube, plus the ones the review named.
SIDEBAR_SPREAD = [f"#{r:02x}{g:02x}{b:02x}" for r in (0, 0x55, 0xAA, 0xFF) for g in (0, 0x55, 0xAA, 0xFF)
                  for b in (0, 0x55, 0xAA, 0xFF)] + ["#ffd200", "#e11d48", "#2563eb", "#00c2ff", "#1a3d7c", "#7a4a1c"]


def _quiet(sidebar):
    """--sidebar-muted-foreground, color-mix(in srgb,#fff 80%,<sidebar>), as the browser mixes it (half up)."""
    h = normalise(sidebar)
    return "#" + "".join(f"{math.floor(255 * 0.8 + int(h[i:i + 2], 16) * 0.2 + 0.5):02x}" for i in (1, 3, 5))


@pytest.mark.parametrize("key", THEME_KEYS)
def test_the_sidebars_quieter_text_reaches_the_themes_ratio(key):
    short = [(c, s) for c in SIDEBAR_SPREAD if contrast(_quiet(s := for_sidebar(c, key)), s) < ratio(key)]
    assert short == []


def test_the_review_vectors_on_high_contrast():
    # 80 % white over #695500 was 5.32:1, and over the red's sidebar 4.83:1.
    for c in ("#ffd200", "#e11d48"):
        s = for_sidebar(c, "high_contrast")
        assert contrast(_quiet(s), s) >= 7 and contrast(s, "#ffffff") >= 7
    assert for_sidebar("#ffd200", "high_contrast") == SIDEBAR_HC_FFD200
    assert for_sidebar("#e11d48", "high_contrast") == SIDEBAR_HC_E11D48
