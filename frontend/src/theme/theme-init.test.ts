import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { ACTIVE_ORG_KEY, setActiveOrgId } from "@/auth/active-org";
import type { Branding } from "@/types/api";
import { applyBranding, brandCss, lookCss, lookFrom, type OrgLook } from "./branding";
import { THEME_KEYS, THEME_VARS } from "./themes";

// The sheets as the build names them (vitest serves them from node_modules instead).
vi.mock("./fonts", async (importOriginal) => {
  const real = await importOriginal<typeof import("./fonts")>();
  const sheets = (name: string) => [400, 500, 600, 700].map((w) => `/assets/${w}-${name}.css`);
  return {
    ...real,
    FONT_SHEETS: {
      inter: sheets("Inter1a2B"),
      ibm_plex_sans: sheets("Plex3c4D"),
      noto_sans: sheets("Noto5e6F"),
      ibm_plex_sans_arabic: sheets("Arab7g8H"),
    },
  };
});

const code = readFileSync(resolve(__dirname, "../../public/theme-init.js"), "utf8");
const run = () => new Function(code)();
const style = () => document.getElementById("org-brand");
const fontLinks = () => [...document.querySelectorAll<HTMLLinkElement>("link[data-org-font]")];
const hrefs = () => fontLinks().map((l) => l.getAttribute("href"));
const cached = { tenantId: 7, color_light: "#1a5fb4", color_dark: "#78aeed", color_sidebar: "#164c90" };
const cache = (value: unknown) => localStorage.setItem("ng:brand:last", JSON.stringify(value));
const unpaint = () => {
  style()?.remove();
  for (const l of fontLinks()) l.remove();
};

const brand: Branding = {
  color_light: "#1a5fb4",
  color_dark: "#78aeed",
  color_sidebar: "#164c90",
  theme: "keevah",
  accent_light: null,
  accent_dark: null,
  font: "fira_sans",
  font_faces: [],
  logo_light_url: null,
  logo_dark_url: null,
};
const face = (slot: string) => `/api/branding/font/7/${slot}.0123456789abcdef.woff2`;
const COLOURS = {
  "no colours": { color_light: null, color_dark: null, color_sidebar: null, accent_light: null, accent_dark: null },
  brand: { accent_light: null, accent_dark: null },
  "brand and accent": { accent_light: "#dbe8ff", accent_dark: "#1d2a44" },
};
const FONTS = ["fira_sans", "inter", "ibm_plex_sans", "noto_sans", "ibm_plex_sans_arabic", "uploaded"];
/** Every theme × every typeface × with and without the organisation's colours. */
const BRANDINGS: Array<[string, string, string, Branding]> = THEME_KEYS.flatMap((theme) =>
  FONTS.flatMap((font) =>
    Object.entries(COLOURS).map(([colours, given]): [string, string, string, Branding] => [theme, font, colours, {
      ...brand,
      ...given,
      theme,
      font,
      // A variable font without colours, single weights with them.
      font_faces: font !== "uploaded" ? [] : colours === "no colours"
        ? [{ url: face("variable"), weight: "100 900" }]
        : [{ url: face("400"), weight: "400" }, { url: face("700"), weight: "700" }],
    }]),
  ),
);

afterEach(() => {
  unpaint();
  localStorage.clear();
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("theme-init.js branding", () => {
  it("applies the cached colours, the same CSS as applyBranding, for the organisation this tab uses", () => {
    setActiveOrgId(7);
    cache(cached);
    run();
    expect(style()!.textContent).toBe(brandCss("#1a5fb4", "#78aeed", "#164c90"));
  });

  it("uses the last organisation when this tab has none yet, as getActiveOrgId does", () => {
    localStorage.setItem(ACTIVE_ORG_KEY, "7");
    cache(cached);
    run();
    expect(style()).not.toBeNull();
  });

  it("does nothing when the cache is another organisation's", () => {
    // Tab 1 on A rewrote the cache after tab 2 switched to B; a new tab opens on B.
    localStorage.setItem(ACTIVE_ORG_KEY, "9");
    cache(cached);
    run();
    expect(style()).toBeNull();
    // This tab's own choice wins over the last-used one.
    localStorage.setItem(ACTIVE_ORG_KEY, "7");
    sessionStorage.setItem(ACTIVE_ORG_KEY, "9");
    run();
    expect(style()).toBeNull();
  });

  it("does nothing without an organisation (an operator, or signed out) or without a tenant in the cache", () => {
    cache(cached);
    run();
    expect(style()).toBeNull();
    setActiveOrgId(7);
    cache({ ...cached, tenantId: undefined });
    run();
    expect(style()).toBeNull();
  });

  it.each(["/login", "/forgot-password", "/welcome", "/set-password", "/login/", "/LOGIN", "/Set-Password"])("never brands the sign-in page %s", (path) => {
    setActiveOrgId(7);
    cache(cached);
    window.history.replaceState(null, "", path);
    run();
    expect(style()).toBeNull();
    // Nor from a v2 cache, colours or font.
    applyBranding({ ...brand, theme: "sand", font: "inter" }, 7);
    unpaint();
    run();
    expect(style()).toBeNull();
    expect(fontLinks()).toHaveLength(0);
  });

  it("does nothing without a cache, or with a corrupt or malformed one", () => {
    setActiveOrgId(7);
    run();
    expect(style()).toBeNull();
    localStorage.setItem("ng:brand:last", "{not json");
    run();
    expect(style()).toBeNull();
    cache({ tenantId: 7, color_light: "red;}body{display:none", color_dark: null, color_sidebar: "x)}" });
    run();
    expect(style()).toBeNull();
  });
});

describe("theme-init.js, the v2 cache", () => {
  it.each(BRANDINGS)("paints the same CSS and font links as applyBranding: %s, %s, %s", (_t, _f, _c, b) => {
    setActiveOrgId(7);
    applyBranding(b, 7);
    const css = style()?.textContent ?? null;
    const links = hrefs();
    unpaint();
    run();
    expect(style()?.textContent ?? null).toBe(css);
    expect(hrefs()).toEqual(links);
    expect(fontLinks().every((l) => l.rel === "stylesheet")).toBe(true);
  });

  it("accepts exactly the variables a look sets: the theme's, the same list as THEME_VARS", () => {
    const listed = /var VARS = (\[[^\]]*\]);/.exec(code)?.[1];
    expect(listed).toBeDefined();
    expect(JSON.parse(listed!)).toEqual([...THEME_VARS]);
    for (const [, , , b] of BRANDINGS) {
      const look = lookFrom(b);
      for (const name of [...Object.keys(look?.light ?? {}), ...Object.keys(look?.dark ?? {})]) expect(THEME_VARS).toContain(name);
    }
  });

  it("paints no variable a look never sets: not the ring, the yellow or the font", () => {
    setActiveOrgId(7);
    const light = { ring: "#ffffff", wayfinding: "#ffffff", "org-font": "#fff" };
    cache({ v: 2, tenantId: 7, signin: null, look: { light: { ...light, background: "#f6f2ea" }, dark: light, font: null } });
    run();
    expect(style()!.textContent).toBe(":root:not(.dark){--background:#f6f2ea;}");
    unpaint();
    cache({ v: 2, tenantId: 7, signin: null, look: { light, dark: light, font: null } });
    run();
    expect(style()).toBeNull();
  });

  it("keeps its lookCss identical to branding.ts's", () => {
    const source = /function lookCss\(look\) \{[\s\S]*?\n {2}\}\n/.exec(code)?.[0];
    expect(source).toBeDefined();
    const copy = new Function(`${source}; return lookCss;`)() as (look: OrgLook) => string;
    const looks: OrgLook[] = [
      ...BRANDINGS.flatMap(([, , , b]) => lookFrom(b) ?? []),
      { light: {}, dark: {}, font: null },
      { light: { primary: "#000000" }, dark: {}, font: null },
      { light: {}, dark: { primary: "#ffffff" }, font: { family: "Inter", links: ["/assets/400-a.css"], faces: [] } },
      { light: {}, dark: {}, font: { family: "Keevah Org Font", links: [], faces: [{ url: face("variable"), weight: "300 700" }] } },
    ];
    for (const look of looks) expect(copy(look)).toBe(lookCss(look));
  });

  it("paints a v1 cache (no v) exactly as part 1 did", () => {
    setActiveOrgId(7);
    cache({ tenantId: 7, color_light: "#1a5fb4", color_dark: null, color_sidebar: null });
    run();
    expect(style()!.textContent).toBe(brandCss("#1a5fb4", null, null));
    expect(fontLinks()).toHaveLength(0);
  });

  it("paints nothing from entries that aren't a variable and a colour, a bundled sheet, a listed family or the font route", () => {
    setActiveOrgId(7);
    cache({
      v: 2,
      tenantId: 7,
      signin: null,
      look: {
        light: {
          background: "#f6f2ea",
          x: "url(javascript:alert(1))",
          "y;}body{display:none;": "#000000",
          primary: "red;}body{display:none",
          sidebar: "color-mix(in srgb,#fff 80%,#164c90)",
          card: "color-mix(in srgb,url(x) 80%,#164c90)",
          border: 12,
        },
        dark: { background: "expression(alert(1))", foreground: "#e8ebee" },
        font: {
          family: "Inter",
          links: ["https://evil/x.css", "//evil/x.css", "/assets/../x.css", "/assets/400-Inter1a2B.css", "/assets/x.js", 5],
          // Faces belong to the uploaded font only.
          faces: [{ url: face("700"), weight: "700" }],
        },
      },
    });
    run();
    expect(style()!.textContent).toBe(
      ":root:not(.dark){--background:#f6f2ea;--sidebar:color-mix(in srgb,#fff 80%,#164c90);}" +
        ":root.dark{--foreground:#e8ebee}" +
        ':root{--org-font:"Inter","Fira Sans"}',
    );
    expect(hrefs()).toEqual(["/assets/400-Inter1a2B.css"]);
  });

  it("paints only the uploaded font's faces that are on the font route, with a three-digit weight", () => {
    setActiveOrgId(7);
    const font = {
      family: "Keevah Org Font",
      links: ["/assets/400-Inter1a2B.css"],
      faces: [
        { url: "https://evil/f.woff2", weight: "400" },
        { url: "/api/branding/font/7/400.0123.woff2", weight: "400" },
        { url: `${face("500")}) format("woff2")}body{display:none`, weight: "500" },
        { url: face("600"), weight: "600;}body{display:none" },
        { url: face("700"), weight: "700" },
        "nope",
      ],
    };
    cache({ v: 2, tenantId: 7, signin: null, look: { light: {}, dark: {}, font } });
    run();
    expect(style()!.textContent).toBe(
      `@font-face{font-family:"Keevah Org Font";src:url(${face("700")}) format("woff2");font-weight:700;font-display:swap}` +
        ':root{--org-font:"Keevah Org Font","Fira Sans"}html{font-synthesis-weight:none}',
    );
    expect(fontLinks()).toHaveLength(0);
    // No usable face: no font at all, as lookFrom does.
    unpaint();
    cache({ v: 2, tenantId: 7, signin: null, look: { light: {}, dark: {}, font: { ...font, faces: font.faces.slice(0, 4) } } });
    run();
    expect(style()).toBeNull();
  });

  it("drops the whole font for a family outside the list, and paints nothing from an unknown version", () => {
    setActiveOrgId(7);
    const look = { light: { background: "#f6f2ea" }, dark: {}, font: { family: 'Comic Sans"}body{x', links: ["/assets/400-a.css"], faces: [] } };
    cache({ v: 2, tenantId: 7, signin: null, look });
    run();
    expect(style()!.textContent).toBe(":root:not(.dark){--background:#f6f2ea;}");
    expect(fontLinks()).toHaveLength(0);
    unpaint();
    cache({ v: 3, tenantId: 7, look });
    run();
    expect(style()).toBeNull();
    cache({ v: 2, tenantId: 7, look: { light: "x", dark: null, font: null } });
    run();
    expect(style()).toBeNull();
  });
});

describe("theme-init.js on a branded sign-in page", () => {
  it.each(["/o/acme", "/O/ACME/", "/o/acme/set-password", "/o"])("never paints the cached look on %s", (path) => {
    setActiveOrgId(7);
    window.history.replaceState(null, "", path);
    applyBranding({ ...brand, theme: "sand", font: "inter" }, 7);
    unpaint();
    run();
    expect(style()).toBeNull();
    expect(fontLinks()).toHaveLength(0);
  });
});
