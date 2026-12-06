// The organisation's colours, applied as one <style id="org-brand"> element. public/theme-init.js writes the
// same element from the cache before first paint; keep the two in sync.
import type { Branding } from "@/types/api";

const CACHE_KEY = "ng:brand:last";
const STYLE_ID = "org-brand";

export function applyBranding(b: Branding | null, tenantId: number | null) {
  const light = b?.color_light;
  const dark = b?.color_dark;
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
  const darkRule = dark ? `:root.dark{--primary:${dark};--primary-foreground:#14181d}` : "";
  el.textContent = lightRule + darkRule;
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify({ tenantId, color_light: light ?? null, color_dark: dark ?? null }));
  } catch {
    /* private mode */
  }
}
