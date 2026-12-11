"""The six themes as token tables.

Each theme sets the same 32 CSS variables in light and dark. `keevah` holds the values in
frontend/src/index.css and is never written out as overrides. The dashboard reads a generated copy
(frontend/src/lib/themes.json): run `python -m backend.services.themes > frontend/src/lib/themes.json`
after changing a value here. frontend/src/test/contrast.test.ts checks every theme in both modes,
with 7:1 on body text for High Contrast.
"""
import json

THEME_VARS: tuple[str, ...] = (
    "background", "foreground", "card", "card-foreground", "popover", "popover-foreground",
    "primary", "primary-foreground", "secondary", "secondary-foreground", "muted", "muted-foreground",
    "accent", "accent-foreground", "destructive", "border", "input",
    "sidebar", "sidebar-foreground", "sidebar-muted-foreground", "sidebar-accent",
    "sidebar-accent-foreground", "sidebar-border",
    "board-head", "board-head-foreground", "board-rule",
    "tone-success-bg", "tone-success-fg", "tone-warning-bg", "tone-warning-fg",
    "tone-danger-bg", "tone-danger-fg",
)
FONT_KEYS: tuple[str, ...] = ("fira_sans", "inter", "ibm_plex_sans", "noto_sans", "ibm_plex_sans_arabic", "uploaded")

_LIGHT_TONES = dict(tone_success_bg="#e2f2e9", tone_success_fg="#146c43", tone_warning_bg="#fdf0d5",
                    tone_warning_fg="#84480a", tone_danger_bg="#fbe6e3", tone_danger_fg="#a3241a")
_DARK_TONES = dict(tone_success_bg="#10291d", tone_success_fg="#74d6a3", tone_warning_bg="#2e2210",
                   tone_warning_fg="#f3c064", tone_danger_bg="#34171a", tone_danger_fg="#f6a39a")


def _mode(**values: str) -> dict[str, str]:
    table = {name.replace("_", "-"): value for name, value in values.items()}
    assert set(table) == set(THEME_VARS), set(table) ^ set(THEME_VARS)
    return {var: table[var] for var in THEME_VARS}


def _theme(label: str, light: dict[str, str], dark: dict[str, str], ratio: float = 4.5) -> dict:
    return {"label": label, "ratio": ratio, "light": light, "dark": dark}


THEMES: dict[str, dict] = {
    "keevah": _theme(
        "Keevah",
        _mode(
            background="#f3f4f1", foreground="#16191d", card="#ffffff", card_foreground="#16191d",
            popover="#ffffff", popover_foreground="#16191d", primary="#262b33", primary_foreground="#ffffff",
            secondary="#e8eae5", secondary_foreground="#16191d", muted="#eceee9", muted_foreground="#565d66",
            accent="#eceee9", accent_foreground="#16191d", destructive="#b42318", border="#dcdfd8", input="#858b84",
            sidebar="#262b33", sidebar_foreground="#e6e9ec", sidebar_muted_foreground="#aeb6bf",
            sidebar_accent="#323944", sidebar_accent_foreground="#ffffff", sidebar_border="#3a414c",
            board_head="#16191d", board_head_foreground="#b9c1ca", board_rule="#e6e8e3", **_LIGHT_TONES),
        _mode(
            background="#14181d", foreground="#e8ebee", card="#1c2127", card_foreground="#e8ebee",
            popover="#20262d", popover_foreground="#e8ebee", primary="#e8ebee", primary_foreground="#14181d",
            secondary="#262c33", secondary_foreground="#e8ebee", muted="#232930", muted_foreground="#a6afb9",
            accent="#262c33", accent_foreground="#e8ebee", destructive="#f38b80", border="#2c333b", input="#6c7580",
            sidebar="#0f1317", sidebar_foreground="#dde1e5", sidebar_muted_foreground="#9aa3ad",
            sidebar_accent="#1f252c", sidebar_accent_foreground="#ffffff", sidebar_border="#232a31",
            board_head="#0b0e11", board_head_foreground="#a9b2bc", board_rule="#262c33", **_DARK_TONES)),
    "corporate_blue": _theme(
        "Corporate Blue",
        _mode(
            background="#f3f6fa", foreground="#121a26", card="#ffffff", card_foreground="#121a26",
            popover="#ffffff", popover_foreground="#121a26", primary="#1f4e8c", primary_foreground="#ffffff",
            secondary="#e4ebf4", secondary_foreground="#121a26", muted="#e9eef5", muted_foreground="#52606f",
            accent="#e1eaf6", accent_foreground="#121a26", destructive="#b42318", border="#d5dde8", input="#7d8a9a",
            sidebar="#17325a", sidebar_foreground="#e6edf6", sidebar_muted_foreground="#a9bad0",
            sidebar_accent="#234577", sidebar_accent_foreground="#ffffff", sidebar_border="#2c4a77",
            board_head="#121a26", board_head_foreground="#b8c4d4", board_rule="#e2e8f0", **_LIGHT_TONES),
        _mode(
            background="#0f1622", foreground="#e6ecf4", card="#162030", card_foreground="#e6ecf4",
            popover="#1a2538", popover_foreground="#e6ecf4", primary="#8db6ef", primary_foreground="#0f1622",
            secondary="#1f2b3f", secondary_foreground="#e6ecf4", muted="#1b2639", muted_foreground="#a1b0c4",
            accent="#1f2d45", accent_foreground="#e6ecf4", destructive="#f38b80", border="#26344a", input="#66758a",
            sidebar="#0b111b", sidebar_foreground="#dbe4f0", sidebar_muted_foreground="#93a4bb",
            sidebar_accent="#16223a", sidebar_accent_foreground="#ffffff", sidebar_border="#1e2b42",
            board_head="#080d15", board_head_foreground="#a5b4c8", board_rule="#223046", **_DARK_TONES)),
    "emerald": _theme(
        "Emerald",
        _mode(
            background="#f1f6f3", foreground="#13201a", card="#ffffff", card_foreground="#13201a",
            popover="#ffffff", popover_foreground="#13201a", primary="#146c4b", primary_foreground="#ffffff",
            secondary="#e1ece6", secondary_foreground="#13201a", muted="#e6efea", muted_foreground="#4f6158",
            accent="#dcece3", accent_foreground="#13201a", destructive="#b42318", border="#d3e0d8", input="#7a8c82",
            sidebar="#143d2e", sidebar_foreground="#e3efe8", sidebar_muted_foreground="#a5bfb2",
            sidebar_accent="#1f5240", sidebar_accent_foreground="#ffffff", sidebar_border="#2b5442",
            board_head="#13201a", board_head_foreground="#b5c4bb", board_rule="#e0e9e3", **_LIGHT_TONES),
        _mode(
            background="#0f1814", foreground="#e3efe8", card="#15221c", card_foreground="#e3efe8",
            popover="#192820", popover_foreground="#e3efe8", primary="#6fd1a4", primary_foreground="#0f1814",
            secondary="#1e2e26", secondary_foreground="#e3efe8", muted="#1b2a23", muted_foreground="#9fb5aa",
            accent="#1e2e26", accent_foreground="#e3efe8", destructive="#f38b80", border="#26382f", input="#66796e",
            sidebar="#0a120e", sidebar_foreground="#dbe9e1", sidebar_muted_foreground="#94aa9f",
            sidebar_accent="#17261f", sidebar_accent_foreground="#ffffff", sidebar_border="#1d2d25",
            board_head="#080e0b", board_head_foreground="#a3b8ac", board_rule="#22332a", **_DARK_TONES)),
    "slate": _theme(
        "Slate",
        _mode(
            background="#f4f5f7", foreground="#15181d", card="#ffffff", card_foreground="#15181d",
            popover="#ffffff", popover_foreground="#15181d", primary="#3b4656", primary_foreground="#ffffff",
            secondary="#e6e8ec", secondary_foreground="#15181d", muted="#eaecf0", muted_foreground="#565e6b",
            accent="#e6e9ee", accent_foreground="#15181d", destructive="#b42318", border="#dcdfe5", input="#868d99",
            sidebar="#2b313b", sidebar_foreground="#e4e7ec", sidebar_muted_foreground="#aab2be",
            sidebar_accent="#384050", sidebar_accent_foreground="#ffffff", sidebar_border="#424a58",
            board_head="#15181d", board_head_foreground="#b9c0ca", board_rule="#e5e7eb", **_LIGHT_TONES),
        _mode(
            background="#121418", foreground="#e6e8ec", card="#1a1d23", card_foreground="#e6e8ec",
            popover="#1e2128", popover_foreground="#e6e8ec", primary="#c5cbd5", primary_foreground="#121418",
            secondary="#242830", secondary_foreground="#e6e8ec", muted="#21252c", muted_foreground="#a4abb6",
            accent="#242830", accent_foreground="#e6e8ec", destructive="#f38b80", border="#2b3038", input="#6b7480",
            sidebar="#0d0f12", sidebar_foreground="#dde0e5", sidebar_muted_foreground="#99a1ac",
            sidebar_accent="#1d2128", sidebar_accent_foreground="#ffffff", sidebar_border="#252a31",
            board_head="#0a0b0e", board_head_foreground="#a7afb9", board_rule="#262a31", **_DARK_TONES)),
    "sand": _theme(
        "Sand",
        _mode(
            background="#f6f2ea", foreground="#231d14", card="#fffdf8", card_foreground="#231d14",
            popover="#fffdf8", popover_foreground="#231d14", primary="#7a4a1c", primary_foreground="#ffffff",
            secondary="#ebe4d6", secondary_foreground="#231d14", muted="#eee8dc", muted_foreground="#5f5545",
            accent="#efe5d2", accent_foreground="#231d14", destructive="#b42318", border="#e0d7c6", input="#8c8170",
            sidebar="#4a3826", sidebar_foreground="#f0e9dd", sidebar_muted_foreground="#c4b8a4",
            sidebar_accent="#5c4731", sidebar_accent_foreground="#ffffff", sidebar_border="#66503a",
            board_head="#231d14", board_head_foreground="#c4b9a6", board_rule="#e8e0d1", **_LIGHT_TONES),
        _mode(
            background="#18140f", foreground="#f0e9dd", card="#211c15", card_foreground="#f0e9dd",
            popover="#262019", popover_foreground="#f0e9dd", primary="#e2b98a", primary_foreground="#18140f",
            secondary="#2c251c", secondary_foreground="#f0e9dd", muted="#29231a", muted_foreground="#b3a894",
            accent="#2c251c", accent_foreground="#f0e9dd", destructive="#f38b80", border="#342c21", input="#7a6f5e",
            sidebar="#110e0a", sidebar_foreground="#e8e0d2", sidebar_muted_foreground="#a99e8a",
            sidebar_accent="#231d15", sidebar_accent_foreground="#ffffff", sidebar_border="#2a2319",
            board_head="#0d0b08", board_head_foreground="#b5aa96", board_rule="#302920", **_DARK_TONES)),
    "high_contrast": _theme(
        "High Contrast",
        _mode(
            background="#ffffff", foreground="#000000", card="#ffffff", card_foreground="#000000",
            popover="#ffffff", popover_foreground="#000000", primary="#000000", primary_foreground="#ffffff",
            secondary="#f0f0f0", secondary_foreground="#000000", muted="#ededed", muted_foreground="#3d3d3d",
            accent="#e6e6e6", accent_foreground="#000000", destructive="#8f1a10", border="#595959", input="#595959",
            sidebar="#000000", sidebar_foreground="#ffffff", sidebar_muted_foreground="#d9d9d9",
            sidebar_accent="#262626", sidebar_accent_foreground="#ffffff", sidebar_border="#8a8a8a",
            board_head="#000000", board_head_foreground="#e6e6e6", board_rule="#bdbdbd",
            tone_success_bg="#e2f2e9", tone_success_fg="#0b4a2e", tone_warning_bg="#fdf0d5",
            tone_warning_fg="#5f3306", tone_danger_bg="#fbe6e3", tone_danger_fg="#7a1810"),
        _mode(
            background="#000000", foreground="#ffffff", card="#0b0b0b", card_foreground="#ffffff",
            popover="#111111", popover_foreground="#ffffff", primary="#ffffff", primary_foreground="#000000",
            secondary="#1a1a1a", secondary_foreground="#ffffff", muted="#161616", muted_foreground="#d0d0d0",
            accent="#222222", accent_foreground="#ffffff", destructive="#ff9d94", border="#8a8a8a", input="#8a8a8a",
            sidebar="#000000", sidebar_foreground="#ffffff", sidebar_muted_foreground="#d0d0d0",
            sidebar_accent="#1f1f1f", sidebar_accent_foreground="#ffffff", sidebar_border="#6b6b6b",
            board_head="#000000", board_head_foreground="#d9d9d9", board_rule="#3a3a3a",
            tone_success_bg="#10291d", tone_success_fg="#8fe8bb", tone_warning_bg="#2e2210",
            tone_warning_fg="#ffd27a", tone_danger_bg="#34171a", tone_danger_fg="#ffb8b0"),
        ratio=7.0),
}
THEME_KEYS: tuple[str, ...] = ("keevah", "corporate_blue", "emerald", "slate", "sand", "high_contrast")
assert list(THEMES) == list(THEME_KEYS)


def theme_of(key: str | None) -> dict:
    """The theme for a key; an unknown or missing key gives Keevah's."""
    return THEMES.get(key, THEMES["keevah"]) if isinstance(key, str) else THEMES["keevah"]


def ratio(key: str | None) -> float:
    """The contrast ratio body text must reach on this theme."""
    return float(theme_of(key)["ratio"])


if __name__ == "__main__":
    print(json.dumps(THEMES, indent=2))
