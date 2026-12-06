// The organisation's colours, applied as one <style id="org-brand"> element. public/theme-init.js writes the
// same element from the cache before first paint; keep brandCss() and its copy there identical (a test checks).
import type { Branding } from "@/types/api";

const CACHE_KEY = "ng:brand:last";
const STYLE_ID = "org-brand";
const HEX = /^#[0-9a-f]{6}$/i;

const hexOrNull = (v: string | null | undefined) => (v && HEX.test(v) ? v : null);

/**
 * The CSS for a brand. Light theme: `light` on the main buttons and links, and the sidebar's whole token set from
 * `sidebar` (white text at 7:1, so its quieter text, a darker active fill and the yellow marker all stay readable;
 * the marker and the sidebar focus ring stay yellow). Dark theme: `dark` on the main buttons only.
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

export function applyBranding(b: Branding | null, tenantId: number | null) {
  // Only #rrggbb is written into CSS, whatever the server sent.
  const light = hexOrNull(b?.color_light);
  const dark = hexOrNull(b?.color_dark);
  const sidebar = hexOrNull(b?.color_sidebar);
  let el = document.getElementById(STYLE_ID);
  if (!light && !dark && !sidebar) {
    el?.remove();
    try {
      localStorage.removeItem(CACHE_KEY);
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
  el.textContent = brandCss(light, dark, sidebar);
  try {
    localStorage.setItem(
      CACHE_KEY,
      JSON.stringify({ tenantId, color_light: light, color_dark: dark, color_sidebar: sidebar }),
    );
  } catch {
    /* private mode */
  }
}
