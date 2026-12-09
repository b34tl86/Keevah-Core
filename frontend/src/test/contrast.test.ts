// Enforces WCAG 2.2 AA for the design tokens in src/index.css, in both themes:
// 4.5:1 for text (1.4.3) and 3:1 for control borders and focus rings (1.4.11).
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { forDarkText, forSidebar, forWhiteText } from "@/lib/brand-color";
import { brandCss, lookFrom } from "@/theme/branding";
import { THEME_KEYS, themeOf } from "@/theme/themes";

const css = readFileSync(resolve(__dirname, "../index.css"), "utf8");

export function tokens(selector: ":root" | ".dark"): Record<string, string> {
  const start = css.indexOf(`${selector} {`);
  const block = css.slice(start, css.indexOf("}", start));
  return Object.fromEntries(
    [...block.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)].map((m) => [m[1]!, m[2]!]),
  );
}

function luminance(hex: string): number {
  const channel = (i: number) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

const TEXT_PAIRS: Array<[string, string]> = [
  ["foreground", "background"],
  ["foreground", "card"],
  ["card-foreground", "card"],
  ["popover-foreground", "popover"],
  ["muted-foreground", "background"],
  ["muted-foreground", "card"],
  ["muted-foreground", "muted"],
  ["primary-foreground", "primary"],
  ["primary", "background"],
  ["primary", "card"],
  ["secondary-foreground", "secondary"],
  ["accent-foreground", "accent"],
  ["destructive", "card"],
  ["destructive", "background"],
  ["sidebar-foreground", "sidebar"],
  ["sidebar-accent-foreground", "sidebar-accent"],
  ["sidebar-primary-foreground", "sidebar-primary"],
  ["sidebar-muted-foreground", "sidebar"],
  ["sidebar-accent-foreground", "sidebar"],
  ["board-head-foreground", "board-head"],
  ...["success", "info", "warning", "danger", "violet", "indigo", "neutral"].map(
    (t) => [`tone-${t}-fg`, `tone-${t}-bg`] as [string, string],
  ),
];

const UI_PAIRS: Array<[string, string]> = [
  ["input", "card"],
  ["input", "background"],
  ["ring", "background"],
  ["ring", "card"],
  ["wayfinding", "sidebar"], // the "you are here" bar on the sign panel
  ["sidebar-ring", "sidebar"],
  // Busiest times: the three busiest shades stand out from the card they sit on.
  ["heat-3", "card"],
  ["heat-4", "card"],
  ["heat-5", "card"],
];

describe.each([":root", ".dark"] as const)("design tokens %s", (selector) => {
  const t = tokens(selector);

  it.each(TEXT_PAIRS)("text %s on %s is at least 4.5:1", (fg, bg) => {
    expect(t[fg], fg).toBeDefined();
    expect(t[bg], bg).toBeDefined();
    expect(contrast(t[fg]!, t[bg]!)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(UI_PAIRS)("control %s on %s is at least 3:1", (fg, bg) => {
    expect(contrast(t[fg]!, t[bg]!)).toBeGreaterThanOrEqual(3);
  });
});

// Branding (#22): an organisation's colour replaces some light tokens (src/theme/branding.ts brandCss). Every pair
// above must still hold with the brand applied, for colours Keevah had to adjust (and one it didn't).
const mixChannel = (a: string, b: string, p: number, i: number) =>
  Math.round(parseInt(a.slice(i, i + 2), 16) * p + parseInt(b.slice(i, i + 2), 16) * (1 - p));
const full = (hex: string) => (hex.length === 4 ? `#${[...hex.slice(1)].map((c) => c + c).join("")}` : hex);

/** Resolves a brand token: a hex, or color-mix(in srgb,A N%,B) as the browser does in sRGB. */
function resolveToken(value: string): string {
  const m = /^color-mix\(in srgb,(#[0-9a-f]{3,6}) (\d+)%,(#[0-9a-f]{6})\)$/.exec(value);
  if (!m) return full(value);
  const [a, b, p] = [full(m[1]!), m[3]!, Number(m[2]) / 100];
  return `#${[1, 3, 5].map((i) => mixChannel(a, b, p, i).toString(16).padStart(2, "0")).join("")}`;
}

function brandedLight(brand: string): Record<string, string> {
  const css = brandCss(forWhiteText(brand), forDarkText(brand), forSidebar(brand));
  const block = /:root:not\(\.dark\)\{([^}]*)\}/.exec(css)![1]!;
  const overrides = Object.fromEntries(
    block.split(";").filter(Boolean).map((decl) => {
      const [name, value] = decl.split(/:(.*)/s) as [string, string];
      return [name.replace(/^--/, ""), resolveToken(value)];
    }),
  );
  return { ...tokens(":root"), ...overrides };
}

describe.each(["#ffd200", "#00c2ff", "#00ff00", "#1a3d7c"])("light tokens branded %s", (brand) => {
  const t = brandedLight(brand);

  it("derives the sidebar from its own colour and keeps the yellow", () => {
    expect(t.sidebar).toBe(forSidebar(brand));
    expect(t.primary).toBe(forWhiteText(brand));
    for (const kept of ["wayfinding", "sidebar-ring", "sidebar-primary", "ring"]) expect(t[kept]).toBe(tokens(":root")[kept]);
  });

  it.each(TEXT_PAIRS)("text %s on %s is at least 4.5:1", (fg, bg) => {
    expect(contrast(t[fg]!, t[bg]!)).toBeGreaterThanOrEqual(4.5);
  });

  it.each([...UI_PAIRS, ["wayfinding", "sidebar-accent"], ["sidebar-ring", "sidebar-accent"]] as Array<[string, string]>)(
    "control %s on %s is at least 3:1",
    (fg, bg) => {
      expect(contrast(t[fg]!, t[bg]!)).toBeGreaterThanOrEqual(3);
    },
  );

  it("keeps the active fill distinct from the sidebar", () => {
    expect(t["sidebar-accent"]).not.toBe(t.sidebar);
  });
});

// Dark theme: the brand replaces --primary only; it must hold as text and as a fill on every dark surface.
describe.each(["#ffd200", "#00c2ff", "#00ff00", "#1a3d7c", "#5b2a86", "#000000"])("dark tokens branded %s", (brand) => {
  const css = brandCss(forWhiteText(brand), forDarkText(brand), forSidebar(brand));
  const block = /:root\.dark\{([^}]*)\}/.exec(css)![1]!;
  const overrides = Object.fromEntries(
    block.split(";").filter(Boolean).map((decl) => {
      const [name, value] = decl.split(/:(.*)/s) as [string, string];
      return [name.replace(/^--/, ""), resolveToken(value)];
    }),
  );
  const t = { ...tokens(".dark"), ...overrides };

  it("changes only --primary and its text", () => {
    expect(Object.keys(overrides).sort()).toEqual(["primary", "primary-foreground"]);
  });

  it.each([...TEXT_PAIRS, ["primary", "popover"]] as Array<[string, string]>)("text %s on %s is at least 4.5:1", (fg, bg) => {
    expect(contrast(t[fg]!, t[bg]!)).toBeGreaterThanOrEqual(4.5);
  });
});

// Themes (#22): every theme sets the whole palette over index.css, so every pair must hold on each one, in both modes.
// Body text reaches the theme's own ratio (7:1 on High Contrast); controls need 3:1.
const BODY_PAIRS: Array<[string, string]> = [
  ["foreground", "background"],
  ["foreground", "card"],
  ["card-foreground", "card"],
  ["popover-foreground", "popover"],
  ["muted-foreground", "background"],
  ["muted-foreground", "card"],
  ["primary-foreground", "primary"],
  ["primary", "background"],
  ["accent-foreground", "accent"],
  ["sidebar-foreground", "sidebar"],
];

describe.each(THEME_KEYS.flatMap((key) => (["light", "dark"] as const).map((mode) => [key, mode] as const)))(
  "theme %s %s",
  (key, mode) => {
    const theme = themeOf(key);
    const t = { ...tokens(mode === "light" ? ":root" : ".dark"), ...theme[mode] };

    it.each(TEXT_PAIRS)("text %s on %s is at least 4.5:1", (fg, bg) => {
      expect(t[fg], fg).toBeDefined();
      expect(t[bg], bg).toBeDefined();
      expect(contrast(t[fg]!, t[bg]!)).toBeGreaterThanOrEqual(4.5);
    });

    it.each(BODY_PAIRS)("body text %s on %s reaches the theme ratio", (fg, bg) => {
      expect(contrast(t[fg]!, t[bg]!)).toBeGreaterThanOrEqual(theme.ratio);
    });

    it.each(UI_PAIRS)("control %s on %s is at least 3:1", (fg, bg) => {
      expect(contrast(t[fg]!, t[bg]!)).toBeGreaterThanOrEqual(3);
    });

    it("keeps the active fill distinct from the sidebar", () => {
      expect(t["sidebar-accent"]).not.toBe(t.sidebar);
    });
  },
);

// The sidebar's quieter text (#22 review). An organisation's Sidebar colour (or its Brand, which a blank Sidebar
// follows) sets the whole light sign-panel set; its muted text, 80 % white over it, must reach the theme's ratio too:
// 7:1 on High Contrast. Same spread as tests/test_brand_color.py.
const CUBE = [0x00, 0x55, 0xaa, 0xff].map((v) => v.toString(16).padStart(2, "0"));
const SIDEBAR_SPREAD = [
  ...CUBE.flatMap((r) => CUBE.flatMap((g) => CUBE.map((b) => `#${r}${g}${b}`))),
  "#ffd200",
  "#e11d48",
  "#2563eb",
  "#00c2ff",
  "#1a3d7c",
  "#7a4a1c",
];

describe.each(THEME_KEYS)("theme %s with an organisation's sidebar", (key) => {
  it("keeps the sidebar's text and its quieter text at the theme's ratio", () => {
    const r = themeOf(key).ratio;
    const short: string[] = [];
    for (const c of SIDEBAR_SPREAD) {
      const look = lookFrom({
        theme: key,
        color_light: null,
        color_dark: null,
        color_sidebar: forSidebar(c, key),
        accent_light: null,
        accent_dark: null,
        logo_light_url: null,
        logo_dark_url: null,
        font: "fira_sans",
        font_faces: [],
      })!;
      const sidebar = look.light.sidebar!;
      for (const fg of ["sidebar-foreground", "sidebar-muted-foreground"]) {
        const ratio = contrast(resolveToken(look.light[fg]!), sidebar);
        if (ratio < r) short.push(`${c} → ${sidebar}: ${fg} ${ratio.toFixed(2)}`);
      }
    }
    expect(short).toEqual([]);
  });
});
