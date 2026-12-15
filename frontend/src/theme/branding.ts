// The organisation's look (#22): its theme, its colours and its typeface, applied as one <style id="org-brand">
// element, plus <link data-org-font> sheets for a bundled font. public/theme-init.js paints the same from the cache
// before first paint; keep lookCss() and brandCss() identical to their copies there (a test checks).
import type { Branding } from "@/types/api";
import { FONT_FAMILY, FONT_SHEETS, syncFontSheets } from "./fonts";
import { THEMES, themeOf } from "./themes";

export const BRAND_CACHE_KEY = "ng:brand:last";
/** An organisation's short name (backend/schemas/common.py Subdomain). */
export const SHORT_NAME = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
const STYLE_ID = "org-brand";
const HEX = /^#[0-9a-f]{6}$/i;
/** An uploaded font's file, as the server names it (backend/services/brand_fonts.py face_url). */
export const FACE_URL = /^\/api\/branding\/font\/\d+\/(?:400|500|600|700|variable)\.[0-9a-f]{16}\.woff2$/;
/** "400", or "300 700" for a variable font. */
export const FACE_WEIGHT = /^\d{3}( \d{3})?$/;

/** The short name of the branded sign-in page last used here, or null. The cache is untrusted: only a short name counts. */
export function rememberedSignin(): string | null {
  try {
    const s = JSON.parse(localStorage.getItem(BRAND_CACHE_KEY) || "null")?.signin;
    return typeof s === "string" && SHORT_NAME.test(s) ? s : null;
  } catch {
    return null;
  }
}

/** Where signed-out people go: their organisation's sign-in page, else /login. */
export const signinPath = () => {
  const s = rememberedSignin();
  return s ? `/o/${s}` : "/login";
};

const hexOrNull = (v: string | null | undefined) => (v && HEX.test(v) ? v : null);

/** What the organisation's look sets: CSS variables (names without "--") for each mode, and its typeface. */
export interface OrgLook {
  light: Record<string, string>;
  dark: Record<string, string>;
  font: { family: string; links: string[]; faces: { url: string; weight: string }[] } | null;
}

/**
 * Part 1's CSS for a brand (v1.21.0), kept for its cache and to pin lookCss to it. Light theme: `light` on the main
 * buttons and links, and the sidebar's whole token set from `sidebar` (white text at 7:1, so its quieter text, a
 * darker active fill and the yellow marker all stay readable; the marker and the sidebar focus ring stay yellow).
 * Dark theme: `dark` on the main buttons only.
 */
export function brandCss(light: string | null, dark: string | null, sidebar: string | null): string {
  let css = "";
  if (light || sidebar) {
    css += ":root:not(.dark){";
    if (light) css += `--primary:${light};--primary-foreground:#fff;`;
    if (sidebar)
      css +=
        `--sidebar:${sidebar};--sidebar-foreground:#fff;` +
        `--sidebar-muted-foreground:color-mix(in srgb,#fff 80%,${sidebar});` +
        `--sidebar-accent:color-mix(in srgb,#000 30%,${sidebar});--sidebar-accent-foreground:#fff;` +
        `--sidebar-border:color-mix(in srgb,#fff 16%,${sidebar});`;
    css += "}";
  }
  if (dark) css += `:root.dark{--primary:${dark};--primary-foreground:#14181d}`;
  return css;
}

/** The sidebar's light tokens from its colour, as part 1 derives them. */
function sidebarTokens(sidebar: string): Record<string, string> {
  return {
    sidebar,
    "sidebar-foreground": "#fff",
    "sidebar-muted-foreground": `color-mix(in srgb,#fff 80%,${sidebar})`,
    "sidebar-accent": `color-mix(in srgb,#000 30%,${sidebar})`,
    "sidebar-accent-foreground": "#fff",
    "sidebar-border": `color-mix(in srgb,#fff 16%,${sidebar})`,
  };
}

/** The theme's values, then the overrides after them, each variable once. */
function block(theme: Record<string, string>, overrides: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [name, value] of Object.entries(theme)) if (!Object.hasOwn(overrides, name)) out[name] = value;
  return Object.assign(out, overrides);
}

function fontOf(b: Branding): OrgLook["font"] {
  if (b.font === "uploaded") {
    const faces = (b.font_faces ?? [])
      .filter((f) => typeof f?.url === "string" && FACE_URL.test(f.url) && typeof f.weight === "string" && FACE_WEIGHT.test(f.weight))
      .map(({ url, weight }) => ({ url, weight }));
    // No usable file: Fira Sans, as the server does once the last file is removed.
    return faces.length ? { family: FONT_FAMILY.uploaded, links: [], faces } : null;
  }
  if (!Object.hasOwn(FONT_SHEETS, b.font)) return null; // Fira Sans (index.css loads it), or a key this build lacks
  const key = b.font as keyof typeof FONT_SHEETS;
  return { family: FONT_FAMILY[key], links: [...FONT_SHEETS[key]], faces: [] };
}

/**
 * The look for an organisation's branding, or null when there's nothing to paint. Only #rrggbb colours and font
 * files on the font route are taken, whatever the server sent.
 * - Each mode: the theme's values (none for Keevah's, which index.css holds), then the brand on the main buttons
 *   with the theme's own text on it, then the accent, then (light only) the sidebar's token set. A blank Sidebar
 *   colour already follows Brand on the server; the dark sidebar stays the theme's.
 * - Never the focus ring or the yellow marker: they're Keevah's wayfinding signal.
 */
export function lookFrom(b: Branding | null): OrgLook | null {
  if (!b) return null;
  const theme = themeOf(b.theme);
  const own = theme !== THEMES.keevah;
  const brandLight = hexOrNull(b.color_light);
  const brandDark = hexOrNull(b.color_dark);
  const sidebar = hexOrNull(b.color_sidebar);
  const accentLight = hexOrNull(b.accent_light);
  const accentDark = hexOrNull(b.accent_dark);

  const light: Record<string, string> = {};
  if (brandLight) {
    const text = theme.light["primary-foreground"]!;
    light.primary = brandLight;
    light["primary-foreground"] = text === "#ffffff" ? "#fff" : text; // part 1 wrote white as #fff
  }
  if (accentLight) light.accent = accentLight;
  if (sidebar) Object.assign(light, sidebarTokens(sidebar));

  const dark: Record<string, string> = {};
  if (brandDark) {
    dark.primary = brandDark;
    dark["primary-foreground"] = theme.dark["primary-foreground"]!; // #000000 on High Contrast keeps 7:1
  }
  if (accentDark) dark.accent = accentDark;

  const look: OrgLook = {
    light: block(own ? theme.light : {}, light),
    dark: block(own ? theme.dark : {}, dark),
    font: fontOf(b),
  };
  return Object.keys(look.light).length || Object.keys(look.dark).length || look.font ? look : null;
}

/**
 * The CSS for a look: `:root:not(.dark){…}` and `:root.dark{…}`, then the typeface. A v1.21.0 organisation's look
 * gives brandCss's bytes exactly. The family always has Fira Sans behind it, so text never disappears.
 */
export function lookCss(look: OrgLook): string {
  let css = "";
  // The light block ends every declaration with ";" and the dark block not its last: part 1's exact bytes.
  const light = Object.keys(look.light).map((k) => `--${k}:${look.light[k]};`).join("");
  const dark = Object.keys(look.dark).map((k) => `--${k}:${look.dark[k]}`).join(";");
  if (light) css += `:root:not(.dark){${light}}`;
  if (dark) css += `:root.dark{${dark}}`;
  const font = look.font;
  if (font) {
    for (const f of font.faces)
      css += `@font-face{font-family:"${font.family}";src:url(${f.url}) format("woff2");font-weight:${f.weight};font-display:swap}`;
    css += `:root{--org-font:"${font.family}","Fira Sans"}`;
    // Missing weights map to the nearest file the organisation gave; the browser never fakes bold.
    if (font.faces.length) css += "html{font-synthesis-weight:none}";
  }
  return css;
}

/** Applies an organisation's look, or removes it (null), and keeps it for first paint (cache v2). */
export function applyBranding(b: Branding | null, tenantId: number | null) {
  const look = lookFrom(b);
  const signin = rememberedSignin();
  syncFontSheets(look?.font?.links ?? []);
  let el = document.getElementById(STYLE_ID);
  if (!look) {
    el?.remove();
    try {
      if (signin) localStorage.setItem(BRAND_CACHE_KEY, JSON.stringify({ v: 2, tenantId: null, look: null, signin }));
      else localStorage.removeItem(BRAND_CACHE_KEY);
    } catch {
      /* private mode */
    }
    return;
  }
  if (!el) {
    el = document.createElement("style");
    el.id = STYLE_ID;
    document.head.appendChild(el);
  }
  el.textContent = lookCss(look);
  try {
    localStorage.setItem(BRAND_CACHE_KEY, JSON.stringify({ v: 2, tenantId, look, signin }));
  } catch {
    /* private mode */
  }
}
