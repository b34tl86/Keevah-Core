"""The dashboard reads frontend/src/lib/themes.json. Keep it equal to the backend's table:
python -m backend.services.themes > frontend/src/lib/themes.json"""
import json
import re
from pathlib import Path

from backend.services.themes import FONT_KEYS, THEME_KEYS, THEME_VARS, THEMES, ratio, theme_of

THEMES_JSON = Path(__file__).resolve().parent.parent / "frontend" / "src" / "lib" / "themes.json"


def test_frontend_themes_match_the_backend():
    assert json.loads(THEMES_JSON.read_text()) == THEMES


def test_every_theme_sets_exactly_the_theme_vars_in_both_modes():
    assert len(THEME_VARS) == 32 and len(set(THEME_VARS)) == 32
    assert list(THEMES) == list(THEME_KEYS)
    for key, theme in THEMES.items():
        assert set(theme) == {"label", "ratio", "light", "dark"}, key
        for mode in ("light", "dark"):
            assert list(theme[mode]) == list(THEME_VARS), (key, mode)
            assert all(re.fullmatch(r"#[0-9a-f]{6}", v) for v in theme[mode].values()), (key, mode)
        assert theme["light"]["primary-foreground"] == "#ffffff", key
        assert theme["dark"]["primary-foreground"] == theme["dark"]["background"], key


def test_unknown_theme_is_keevah():
    assert theme_of("nope") is THEMES["keevah"]
    assert theme_of(None) is THEMES["keevah"]
    assert theme_of("sand") is THEMES["sand"]
    assert ratio("high_contrast") == 7.0
    assert ratio("emerald") == 4.5
    assert ratio(None) == 4.5


def test_font_keys():
    assert FONT_KEYS == ("fira_sans", "inter", "ibm_plex_sans", "noto_sans", "ibm_plex_sans_arabic", "uploaded")
