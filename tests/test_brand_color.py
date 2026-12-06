import math
import re

import pytest

from backend.services.branding import (
    PAGE_GROUND, _to_oklch, contrast, for_dark_text, for_sidebar, for_white_text, normalise, safe_hex,
)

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
