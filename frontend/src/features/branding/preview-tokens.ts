// What the Branding page's preview paints on its own panel: the theme's values for the mode shown (Keevah's from
// THEMES.keevah, which a test keeps equal to index.css), then the organisation's look on top. Set through the
// panel's style, so it shows the chosen mode whatever the viewer's, and the unsaved values, not those live on the page.
import type { CSSProperties } from "react";
import { forWhiteText } from "@/lib/brand-color";
import type { OrgLook } from "@/theme/branding";
import { themeOf } from "@/theme/themes";

/** The header colour of a call email with no brand colour (backend/services/branding.py DEFAULT_EMAIL_COLOR). */
export const DEFAULT_EMAIL_COLOR = "#0f172a";

export type PreviewMode = "light" | "dark";

/** The panel's CSS variables for `mode`: every one the theme sets, then the look's overrides. */
export function previewStyle(theme: string, mode: PreviewMode, look: OrgLook | null): CSSProperties {
  const vars: Record<string, string> = { colorScheme: mode };
  for (const [name, value] of Object.entries({ ...themeOf(theme)[mode], ...look?.[mode] })) vars[`--${name}`] = value;
  return vars as CSSProperties;
}

/** A call email's header band, as backend/services/branding.py email_brand picks it: the brand colour for the
 *  theme, else a theme's own primary, else (Keevah's theme) the default. */
export function emailColour(brand: string | null, theme: string): string {
  if (brand) return forWhiteText(brand, theme);
  const own = themeOf(theme);
  return own === themeOf("keevah") ? DEFAULT_EMAIL_COLOR : own.light.primary!;
}

export type PreviewScreen = "desktop" | "phone";
