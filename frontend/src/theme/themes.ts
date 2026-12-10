// The six themes as token tables. The table lives in backend/services/themes.py; src/lib/themes.json is generated
// from it (python -m backend.services.themes > frontend/src/lib/themes.json) and a backend test keeps them equal.
import themesJson from "@/lib/themes.json";

export type ThemeKey = "keevah" | "corporate_blue" | "emerald" | "slate" | "sand" | "high_contrast";
export type ThemeDef = { label: string; ratio: number; light: Record<string, string>; dark: Record<string, string> };

export const THEMES = themesJson as Record<ThemeKey, ThemeDef>;
/** Picker order. */
export const THEME_KEYS = Object.keys(THEMES) as ThemeKey[];
/** The variables every theme sets, in light and dark. */
export const THEME_VARS: readonly string[] = Object.keys(THEMES.keevah.light);

/** The theme for a key; an unknown or missing key gives Keevah's. */
export function themeOf(key: string | null | undefined): ThemeDef {
  return key != null && Object.hasOwn(THEMES, key) ? THEMES[key as ThemeKey] : THEMES.keevah;
}
