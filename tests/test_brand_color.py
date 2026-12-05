import math
import re

import pytest

from backend.services.branding import _to_oklch, contrast, for_dark_text, for_white_text, normalise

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
    assert for_white_text("#ffd200") == "#8e7400"
    assert for_white_text("#00c2ff") == "#007da6"
    assert for_dark_text("#1a3d7c") == "#5980c5"
    assert for_dark_text("#5b2a86") == "#9b6ccd"
    # gamut clipping: pure green is out of range once darkened, so chroma is reduced
    assert for_white_text("#00ff00") == "#008900"


@pytest.mark.parametrize("c", ["#000000", "#ffffff", "#ff0000", "#00ff00", "#0000ff", "#ffd200"])
def test_always_valid_hex_and_readable(c):
    w, d = for_white_text(c), for_dark_text(c)
    assert HEX.match(w) and HEX.match(d)
    assert contrast(w, "#ffffff") >= 4.5
    assert contrast(d, "#14181d") >= 4.5
    assert math.isfinite(contrast(w, d))
