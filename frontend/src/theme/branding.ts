// The organisation's colours, applied as one <style id="org-brand"> element. public/theme-init.js writes the
// same element from the cache before first paint; keep the two in sync.
import type { Branding } from "@/types/api";

const CACHE_KEY = "ng:brand:last";
const STYLE_ID = "org-brand";
const HEX = /^#[0-9a-f]{6}$/i;

export function applyBranding(b: Branding | null, tenantId: number | null) {
  // Only #rrggbb is written into CSS, whatever the server sent.
  const light =
    b?.color_light && HEX.test(b.color_light) ? b.color_light : null;
  const dark = b?.color_dark && HEX.test(b.color_dark) ? b.color_dark : null;
  let el = document.getElementById(STYLE_ID);
  if (!light && !dark) {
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
  const lightRule = light
    ? `:root:not(.dark){--primary:${light};--sidebar:${light};--primary-foreground:#fff;--sidebar-foreground:#fff}`
    : "";
  const darkRule = dark
    ? `:root.dark{--primary:${dark};--primary-foreground:#14181d}`
    : "";
  el.textContent = lightRule + darkRule;
  try {
    localStorage.setItem(
      CACHE_KEY,
      JSON.stringify({ tenantId, color_light: light, color_dark: dark }),
    );
  } catch {
    /* private mode */
  }
}
