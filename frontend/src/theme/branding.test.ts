import type { Branding } from "@/types/api";
import { applyBranding, brandCss, lookCss, lookFrom, rememberedSignin, signinPath, type OrgLook } from "./branding";
import { FONT_SHEETS, loadFontSheets } from "./fonts";
import { THEME_VARS, THEMES } from "./themes";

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
const style = () => document.getElementById("org-brand");
const fontLinks = () => [...document.querySelectorAll<HTMLLinkElement>("link[data-org-font]")];
const lightBlock = (css: string) => /:root:not\(\.dark\)\{([^}]*)\}/.exec(css)?.[1] ?? "";
const darkBlock = (css: string) => /:root\.dark\{([^}]*)\}/.exec(css)?.[1] ?? "";
const face = (slot: string, hash = "0123456789abcdef") => `/api/branding/font/7/${slot}.${hash}.woff2`;

const previews = () => [...document.querySelectorAll<HTMLLinkElement>("link[data-font-preview]")];
const linksTo = (href: string) => [...document.querySelectorAll("link")].filter((l) => l.getAttribute("href") === href);

afterEach(() => {
  applyBranding(null, null);
  for (const l of [...fontLinks(), ...previews()]) l.remove();
  localStorage.clear();
});

describe("applyBranding", () => {
  it("writes one style element with the light and dark rules", () => {
    applyBranding(brand, 7);
    applyBranding(brand, 7);
    expect(document.querySelectorAll("#org-brand")).toHaveLength(1);
    const css = style()!.textContent!;
    expect(css).toBe(brandCss("#1a5fb4", "#78aeed", "#164c90"));
    expect(css).toContain(":root:not(.dark){--primary:#1a5fb4;--primary-foreground:#fff;--sidebar:#164c90;--sidebar-foreground:#fff;");
    expect(css).toContain(":root.dark{--primary:#78aeed;--primary-foreground:#14181d}");
  });

  it("derives the whole sidebar token set from the sidebar colour and leaves the yellow alone", () => {
    const css = brandCss("#1a5fb4", null, "#164c90");
    expect(css).toContain("--sidebar-muted-foreground:color-mix(in srgb,#fff 80%,#164c90);");
    expect(css).toContain("--sidebar-accent:color-mix(in srgb,#000 30%,#164c90);--sidebar-accent-foreground:#fff;");
    expect(css).toContain("--sidebar-border:color-mix(in srgb,#fff 16%,#164c90);");
    expect(css).not.toMatch(/--wayfinding|--sidebar-ring|--sidebar-primary|--ring/);
  });

  it("scopes each rule to its theme, so toggling .dark switches --primary", () => {
    applyBranding(brand, 7);
    const css = style()!.textContent!;
    // The light block must not match under .dark (it would also override the dark --sidebar); the dark block needs it.
    expect(css.indexOf(":root:not(.dark)")).toBeLessThan(css.indexOf(":root.dark"));
    document.documentElement.classList.add("dark");
    expect(document.documentElement.matches(":root:not(.dark)")).toBe(false);
    expect(document.documentElement.matches(":root.dark")).toBe(true);
    document.documentElement.classList.remove("dark");
    expect(document.documentElement.matches(":root:not(.dark)")).toBe(true);
  });

  it("removes the style for null, and caches (v2) only while branded", () => {
    applyBranding(brand, 7);
    expect(JSON.parse(localStorage.getItem("ng:brand:last")!)).toEqual({
      v: 2,
      tenantId: 7,
      look: lookFrom(brand),
      signin: null,
    });
    applyBranding(null, 7);
    expect(style()).toBeNull();
    expect(localStorage.getItem("ng:brand:last")).toBeNull();
  });

  it("switching from a branded organisation to an unbranded one removes the style", () => {
    applyBranding(brand, 7);
    applyBranding(null, 9);
    expect(style()).toBeNull();
  });

  it("survives storage that throws", () => {
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("denied");
    });
    expect(() => applyBranding(brand, 7)).not.toThrow();
    expect(style()).not.toBeNull();
    spy.mockRestore();
  });
});

describe("applyBranding guard", () => {
  it("ignores values that are not #rrggbb", () => {
    applyBranding({ ...brand, color_light: "red;}body{display:none", color_sidebar: "x)}*{a:b" }, 7);
    const css = style()!.textContent!;
    expect(css).not.toContain("display");
    expect(css).not.toContain(":root:not(.dark)");
    expect(css).toContain(":root.dark{--primary:#78aeed");
    applyBranding({ ...brand, color_light: "nope", color_dark: null, color_sidebar: null }, 7);
    expect(style()).toBeNull();
  });

  it("drops an accent that is not #rrggbb, and a face URL that isn't the font route", () => {
    const css = lookCss(
      lookFrom({
        ...brand,
        accent_light: "red;}body{display:none",
        accent_dark: "#12345",
        font: "uploaded",
        font_faces: [
          { url: "https://evil.example/f.woff2", weight: "400" },
          { url: "/api/branding/font/7/400.0123.woff2", weight: "400" },
          { url: `${face("500")}) format("woff2")}body{display:none`, weight: "500" },
          { url: "javascript:alert(1)", weight: "600" },
          { url: face("700"), weight: "700;}body{display:none" },
          { url: face("variable"), weight: "300 700" },
        ],
      })!,
    );
    expect(css).not.toMatch(/display:none|evil|javascript|[{;]--accent:/);
    expect(css.match(/@font-face/g)).toHaveLength(1);
    expect(css).toContain(`src:url(${face("variable")}) format("woff2");font-weight:300 700;`);
  });

  it("paints no font when every uploaded face is dropped, and nothing at all for a plain look", () => {
    const look = lookFrom({ ...brand, font: "uploaded", font_faces: [{ url: "https://evil.example/f.woff2", weight: "400" }] })!;
    expect(look.font).toBeNull();
    expect(lookCss(look)).not.toContain("--org-font");
    // Keevah's theme, its font and no colours: only a logo, which the shell shows; no style, no cache.
    const plain = { ...brand, color_light: null, color_dark: null, color_sidebar: null, logo_light_url: "/l.png" };
    expect(lookFrom(plain)).toBeNull();
    expect(lookFrom(null)).toBeNull();
    applyBranding(plain, 7);
    expect(style()).toBeNull();
    expect(localStorage.getItem("ng:brand:last")).toBeNull();
  });
});

describe("an organisation branded in v1.21.0 (Keevah theme, Fira Sans, no accent)", () => {
  it.each([
    ["#1a5fb4", "#78aeed", "#164c90"],
    ["#1a5fb4", "#78aeed", null],
    [null, null, "#164c90"],
  ])("gets part 1's CSS byte for byte, light %s dark %s sidebar %s, from the cache too", (light, dark, sidebar) => {
    const b = { ...brand, color_light: light, color_dark: dark, color_sidebar: sidebar };
    const expected = brandCss(light, dark, sidebar);
    expect(lookCss(lookFrom(b)!)).toBe(expected);
    applyBranding(b, 7);
    expect(style()!.textContent).toBe(expected);
    expect(lookCss(JSON.parse(localStorage.getItem("ng:brand:last")!).look as OrgLook)).toBe(expected);
    expect(fontLinks()).toHaveLength(0);
  });
});

describe("themes", () => {
  const sand = { ...brand, theme: "sand" };

  it("writes Sand's light and dark values, with the brand after them in each block", () => {
    const css = lookCss(lookFrom(sand)!);
    expect(css).toContain(`:root:not(.dark){--background:${THEMES.sand.light.background};`);
    expect(css).toContain(`:root.dark{--background:${THEMES.sand.dark.background};`);
    const light = lightBlock(css);
    const dark = darkBlock(css);
    const overridden = new Set(["primary", "primary-foreground", "sidebar", "sidebar-foreground",
      "sidebar-muted-foreground", "sidebar-accent", "sidebar-accent-foreground", "sidebar-border"]);
    for (const name of THEME_VARS) {
      if (!overridden.has(name)) expect(light, name).toContain(`--${name}:${THEMES.sand.light[name]};`);
      if (!["primary", "primary-foreground"].includes(name)) expect(dark, name).toContain(`--${name}:${THEMES.sand.dark[name]}`);
    }
    expect(light.indexOf("--primary:#1a5fb4;")).toBeGreaterThan(light.indexOf(`--tone-danger-fg:${THEMES.sand.light["tone-danger-fg"]};`));
    expect(light.indexOf("--sidebar:#164c90;")).toBeGreaterThan(light.indexOf("--primary:#1a5fb4;"));
    expect(dark.indexOf("--primary:#78aeed")).toBeGreaterThan(dark.indexOf(`--tone-danger-fg:${THEMES.sand.dark["tone-danger-fg"]}`));
    // Each variable once per block, so nothing depends on which of two values wins.
    for (const block of [light, dark]) {
      const names = block.split(";").filter(Boolean).map((d) => d.split(":")[0]);
      expect(new Set(names).size).toBe(names.length);
    }
  });

  it("keeps the dark sidebar the theme's own: the Sidebar colour is for light mode", () => {
    const dark = darkBlock(lookCss(lookFrom(sand)!));
    expect(dark).toContain(`--sidebar:${THEMES.sand.dark.sidebar}`);
    expect(dark).not.toContain("#164c90");
  });

  it("puts each theme's own dark text on the brand, #000000 on High Contrast", () => {
    for (const key of ["keevah", "sand", "high_contrast"] as const) {
      const dark = darkBlock(lookCss(lookFrom({ ...brand, theme: key })!));
      expect(dark).toContain(`--primary:#78aeed;--primary-foreground:${THEMES[key].dark["primary-foreground"]}`);
    }
    expect(THEMES.high_contrast.dark["primary-foreground"]).toBe("#000000");
  });

  it("writes a theme with no colours of the organisation's own", () => {
    const css = lookCss(lookFrom({ ...brand, theme: "emerald", color_light: null, color_dark: null, color_sidebar: null })!);
    expect(lightBlock(css)).toContain(`--primary:${THEMES.emerald.light.primary};`);
    expect(darkBlock(css)).toContain(`--sidebar:${THEMES.emerald.dark.sidebar}`);
  });

  it("falls back to Keevah's for an unknown theme", () => {
    expect(lookCss(lookFrom({ ...brand, theme: "nope" })!)).toBe(brandCss("#1a5fb4", "#78aeed", "#164c90"));
  });

  it("an accent replaces --accent in each mode, between the brand and the sidebar, and never the ring or the yellow", () => {
    const css = lookCss(lookFrom({ ...brand, accent_light: "#dbe8ff", accent_dark: "#1d2a44" })!);
    expect(lightBlock(css)).toContain("--primary-foreground:#fff;--accent:#dbe8ff;--sidebar:#164c90;");
    expect(darkBlock(css)).toContain("--accent:#1d2a44");
    expect(css).not.toMatch(/--ring|--wayfinding|--sidebar-ring/);
    const themed = lookCss(lookFrom({ ...sand, accent_light: "#dbe8ff", accent_dark: "#1d2a44" })!);
    expect(lightBlock(themed)).toContain("--accent:#dbe8ff;");
    expect(lightBlock(themed)).not.toContain(`--accent:${THEMES.sand.light.accent}`);
    expect(darkBlock(themed)).toContain("--accent:#1d2a44");
    expect(themed).not.toMatch(/--ring|--wayfinding|--sidebar-ring/);
  });
});

describe("typefaces", () => {
  it("font inter sets --org-font with Fira Sans behind it and links its four sheets, once", () => {
    applyBranding({ ...brand, font: "inter" }, 7);
    applyBranding({ ...brand, font: "inter" }, 7);
    expect(style()!.textContent).toContain(':root{--org-font:"Inter","Fira Sans"}');
    expect(fontLinks().map((l) => l.getAttribute("href"))).toEqual(FONT_SHEETS.inter);
    expect(fontLinks().every((l) => l.rel === "stylesheet")).toBe(true);
  });

  it.each([
    ["ibm_plex_sans", "IBM Plex Sans"],
    ["noto_sans", "Noto Sans"],
    ["ibm_plex_sans_arabic", "IBM Plex Sans Arabic"],
  ] as const)("font %s uses the family %s", (key, family) => {
    const look = lookFrom({ ...brand, font: key })!;
    expect(look.font).toEqual({ family, links: FONT_SHEETS[key], faces: [] });
    expect(lookCss(look)).toContain(`:root{--org-font:"${family}","Fira Sans"}`);
  });

  it("an unknown font is Fira Sans: no --org-font and no links", () => {
    applyBranding({ ...brand, font: "comic_sans" }, 7);
    expect(style()!.textContent).not.toContain("--org-font");
    expect(fontLinks()).toHaveLength(0);
  });

  it("an uploaded font gives one @font-face per face, and stops the browser faking bold", () => {
    const faces = [
      { url: face("400"), weight: "400" },
      { url: face("400"), weight: "500" },
      { url: face("700", "fedcba9876543210"), weight: "600" },
      { url: face("700", "fedcba9876543210"), weight: "700" },
    ];
    applyBranding({ ...brand, font: "uploaded", font_faces: faces }, 7);
    const css = style()!.textContent!;
    for (const f of faces)
      expect(css).toContain(
        `@font-face{font-family:"Keevah Org Font";src:url(${f.url}) format("woff2");font-weight:${f.weight};font-display:swap}`,
      );
    expect(css.match(/@font-face/g)).toHaveLength(4);
    expect(css).toContain(':root{--org-font:"Keevah Org Font","Fira Sans"}');
    expect(css).toContain("html{font-synthesis-weight:none}");
    expect(fontLinks()).toHaveLength(0);
  });

  it("changing the font swaps the links: the new font's are added and the old font's removed", () => {
    applyBranding({ ...brand, font: "inter" }, 7);
    applyBranding({ ...brand, font: "noto_sans" }, 7);
    expect(fontLinks().map((l) => l.getAttribute("href"))).toEqual(FONT_SHEETS.noto_sans);
    applyBranding({ ...brand, font: "uploaded", font_faces: [{ url: face("variable"), weight: "100 900" }] }, 7);
    expect(fontLinks()).toHaveLength(0);
  });

  it("keeps the typeface previews (loadFontSheets) when it applies a look", () => {
    loadFontSheets("noto_sans");
    applyBranding({ ...brand, font: "inter" }, 7);
    expect(previews().map((l) => l.getAttribute("href"))).toEqual(FONT_SHEETS.noto_sans);
    expect(fontLinks().map((l) => l.getAttribute("href"))).toEqual(FONT_SHEETS.inter);
    applyBranding(null, 9);
    expect(previews().map((l) => l.getAttribute("href"))).toEqual(FONT_SHEETS.noto_sans);
    expect(fontLinks()).toHaveLength(0);
  });

  it("shares one link between a preview and the active font, whichever comes first, and keeps it for the other", () => {
    loadFontSheets("inter");
    applyBranding({ ...brand, font: "inter" }, 7);
    for (const href of FONT_SHEETS.inter) expect(linksTo(href), href).toHaveLength(1);
    expect(fontLinks().map((l) => l.getAttribute("href"))).toEqual(FONT_SHEETS.inter);
    applyBranding(null, 9); // the preview still needs them
    expect(previews().map((l) => l.getAttribute("href"))).toEqual(FONT_SHEETS.inter);
    expect(fontLinks()).toHaveLength(0);

    for (const l of previews()) l.remove();
    applyBranding({ ...brand, font: "noto_sans" }, 7);
    loadFontSheets("noto_sans");
    for (const href of FONT_SHEETS.noto_sans) expect(linksTo(href), href).toHaveLength(1);
    applyBranding({ ...brand, font: "inter" }, 7); // the organisation moves on; the preview keeps Noto
    expect(previews().map((l) => l.getAttribute("href"))).toEqual(FONT_SHEETS.noto_sans);
    expect(fontLinks().map((l) => l.getAttribute("href"))).toEqual(FONT_SHEETS.inter);
  });

  it("switching from tenant 7 (Sand, Inter) to tenant 9 (null) removes the style, every font link and the cache", () => {
    applyBranding({ ...brand, theme: "sand", font: "inter" }, 7);
    expect(fontLinks()).toHaveLength(4);
    const stray = document.createElement("link");
    stray.rel = "stylesheet";
    stray.setAttribute("data-org-font", "");
    stray.href = "/assets/700-x.css";
    document.head.appendChild(stray);
    applyBranding(null, 9);
    expect(style()).toBeNull();
    expect(fontLinks()).toHaveLength(0);
    expect(localStorage.getItem("ng:brand:last")).toBeNull();
  });
});

describe("the remembered sign-in link", () => {
  const KEY = "ng:brand:last";
  const put = (signin: unknown) => localStorage.setItem(KEY, JSON.stringify({ v: 2, tenantId: 7, look: lookFrom(brand), signin }));

  it("applyBranding(null) keeps only the link, or removes the key without one", () => {
    put("acme");
    applyBranding(null, null);
    expect(JSON.parse(localStorage.getItem(KEY)!)).toEqual({ v: 2, tenantId: null, look: null, signin: "acme" });
    put(null);
    applyBranding(null, null);
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it("applyBranding(b, 9) keeps the link", () => {
    put("acme");
    applyBranding(brand, 9);
    expect(JSON.parse(localStorage.getItem(KEY)!)).toMatchObject({ tenantId: 9, signin: "acme" });
  });

  it.each(["//evil.com", "../x", "a/b", "ACME", 42, null])("rememberedSignin ignores %j", (v) => {
    put(v);
    expect(rememberedSignin()).toBeNull();
    expect(signinPath()).toBe("/login");
  });

  it("rememberedSignin ignores broken JSON and reads a good name", () => {
    localStorage.setItem(KEY, "{nope");
    expect(rememberedSignin()).toBeNull();
    put("acme");
    expect(rememberedSignin()).toBe("acme");
    expect(signinPath()).toBe("/o/acme");
  });
});
