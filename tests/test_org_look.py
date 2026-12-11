"""The organisation's look as CSS on the server (#22 part 2): a port of frontend/src/theme/branding.ts lookCss."""
import json
from pathlib import Path

from backend.schemas.branding import BrandingOut, FontFaceOut
from backend.services import branding as b
from backend.services.org_look import look_css, vectors

VECTORS = Path("frontend/src/lib/look-vectors.json")


def _out(**kw) -> BrandingOut:
    base = dict(color_light=None, color_dark=None, color_sidebar=None, logo_light_url=None, logo_dark_url=None,
                theme="keevah", accent_light=None, accent_dark=None, font="fira_sans", font_faces=[])
    base.update(kw)
    return BrandingOut(**base)


def test_vectors_file_is_current():
    assert json.loads(VECTORS.read_text()) == vectors()


def test_v121_brand_only_matches_part_one():
    out = _out(color_light=b.for_white_text("#ffd200"), color_dark=b.for_dark_text("#ffd200"),
               color_sidebar=b.for_sidebar("#ffd200"), font="fira_sans")
    s = out.color_sidebar
    expected = (
        f":root:not(.dark){{--primary:{out.color_light};--primary-foreground:#fff;"
        f"--sidebar:{s};--sidebar-foreground:#fff;"
        f"--sidebar-muted-foreground:color-mix(in srgb,#fff 80%,{s});"
        f"--sidebar-accent:color-mix(in srgb,#000 30%,{s});--sidebar-accent-foreground:#fff;"
        f"--sidebar-border:color-mix(in srgb,#fff 16%,{s});}}"
        f":root.dark{{--primary:{out.color_dark};--primary-foreground:#14181d}}")
    assert look_css(out) == expected


def test_none_and_empty_give_nothing():
    assert look_css(None) == ""
    assert look_css(_out()) == ""


def test_values_that_are_not_colours_are_dropped():
    assert look_css(_out(color_light="#fff;}body{x")) == ""
    css = look_css(_out(accent_light="red", accent_dark="#12345"))
    assert css == ""
    good = "/api/branding/font/7/400.0123456789abcdef.woff2"
    faces = [FontFaceOut(url="/x.woff2", weight="400"), FontFaceOut(url=good, weight="bold"),
             FontFaceOut(url=good + "\n", weight="400")]
    assert look_css(_out(font="uploaded", font_faces=faces)) == ""
    css = look_css(_out(font="uploaded", font_faces=faces + [FontFaceOut(url=good, weight="400")]))
    assert css.count("url(") == 1 and f"url({good})" in css
    for c in vectors():
        assert "<" not in c["css"] and "\\" not in c["css"]
    # the public sign-in routes are accepted too
    pub = "/o/acme-1/font/variable.0123456789abcdef.woff2"
    assert f"url({pub})" in look_css(_out(font="uploaded", font_faces=[FontFaceOut(url=pub, weight="300 700")]))
