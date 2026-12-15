// The Branding page's tests: organisation 7's branding routes, answered as the server answers them, with every write
// recorded and /auth/me reads counted.
import { http, HttpResponse } from "msw";
import { accentDark, accentLight, forDarkText, forSidebar, forWhiteText } from "@/lib/brand-color";
import { server } from "@/test/msw";
import { makeMe } from "@/test/render";
import type { BrandingInput, BrandingSettings, FontFile } from "./api";

export const settings = (overrides: Partial<BrandingSettings> = {}): BrandingSettings => ({
  allowed: true,
  brand_color: null,
  color_light: null,
  color_dark: null,
  color_sidebar: null,
  email_footer: null,
  logo_light_url: null,
  logo_dark_url: null,
  theme: "keevah",
  accent_color: null,
  sidebar_color: null,
  accent_light: null,
  accent_dark: null,
  font: "fira_sans",
  fonts: [],
  fonts_total_bytes: 0,
  signin_welcome: null,
  signin_path: "/o/acme",
  signin_url: null,
  ...overrides,
});

/** A stored font file as the server lists it. */
export const fontFile = (slot: string, bytes = 40 * 1024): FontFile => ({
  slot,
  bytes,
  weight: slot === "variable" ? "100 900" : slot,
  url: `/api/branding/font/7/${slot}.0123456789abcdef.woff2`,
});

/** The colours the server works out from the stored ones, for the theme. */
function withColours(s: BrandingSettings): BrandingSettings {
  const sidebar = s.sidebar_color ?? s.brand_color;
  return {
    ...s,
    color_light: s.brand_color && forWhiteText(s.brand_color, s.theme),
    color_dark: s.brand_color && forDarkText(s.brand_color, s.theme),
    color_sidebar: sidebar && forSidebar(sidebar, s.theme),
    accent_light: s.accent_color && accentLight(s.accent_color, s.theme),
    accent_dark: s.accent_color && accentDark(s.accent_color, s.theme),
  };
}

export interface FontUpload {
  slot: string;
  name: string | null;
  licence: string | null;
}

export function mockBranding(initial: BrandingSettings = settings()) {
  let current = initial;
  const seen = { puts: [] as BrandingInput[], uploads: [] as FontUpload[], removals: [] as string[], meReads: 0 };
  const withFonts = (fonts: FontFile[]): BrandingSettings => ({
    ...current,
    fonts,
    fonts_total_bytes: fonts.reduce((sum, f) => sum + f.bytes, 0),
  });
  server.use(
    http.get("/api/tenants/7/branding", () => HttpResponse.json(current)),
    http.put("/api/tenants/7/branding", async ({ request }) => {
      const body = (await request.json()) as BrandingInput;
      seen.puts.push(body);
      // brand_color and email_footer always; the rest only when sent (an older tab's body leaves them alone).
      const next = { ...current, brand_color: body.brand_color, email_footer: body.email_footer };
      if (body.theme !== undefined) next.theme = body.theme;
      if (body.accent_color !== undefined) next.accent_color = body.accent_color;
      if (body.sidebar_color !== undefined) next.sidebar_color = body.sidebar_color;
      if (body.font !== undefined) next.font = body.font;
      if (body.signin_welcome !== undefined) next.signin_welcome = body.signin_welcome;
      current = withColours(next);
      return HttpResponse.json(current);
    }),
    http.put("/api/tenants/7/branding/font/:slot", async ({ request, params }) => {
      const slot = String(params.slot);
      // Read as text, as a server would see it (see uploadedFileName in @/test/msw).
      const body = await request.text();
      const licence = /name="licence_confirmed"\r\n\r\n([^\r]*)\r\n/.exec(body)?.[1] ?? null;
      seen.uploads.push({ slot, name: /name="file"; filename="([^"]*)"/.exec(body)?.[1] ?? null, licence });
      if (licence !== "true") {
        return HttpResponse.json({ detail: "Confirm you have the right to use this font." }, { status: 422 });
      }
      // A variable font replaces the weights, and a weight replaces the variable font.
      const kept = current.fonts.filter((f) => f.slot !== slot && (slot === "variable" ? false : f.slot !== "variable"));
      const order = ["400", "500", "600", "700", "variable"];
      current = withFonts([...kept, fontFile(slot)].sort((a, b) => order.indexOf(a.slot) - order.indexOf(b.slot)));
      return HttpResponse.json(current);
    }),
    http.delete("/api/tenants/7/branding/font/:slot", ({ params }) => {
      seen.removals.push(String(params.slot));
      current = withFonts(current.fonts.filter((f) => f.slot !== params.slot));
      if (!current.fonts.length && current.font === "uploaded") current = { ...current, font: "fira_sans" };
      return HttpResponse.json(current);
    }),
    http.get("/auth/me", () => {
      seen.meReads += 1;
      return HttpResponse.json(makeMe("admin"));
    }),
  );
  return seen;
}
