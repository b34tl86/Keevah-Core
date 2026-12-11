import { THEME_KEYS, THEMES } from "@/theme/themes";
import { accentDark, accentLight, contrast, forDarkText, forSidebar, forWhiteText, normalise, toOklch } from "./brand-color";

const PAGE_GROUND = THEMES.keevah.light.background!;
const SIDEBAR_HC_FFD200 = "#504000"; // pinned in tests/test_brand_color.py too
const SIDEBAR_HC_E11D48 = "#830023";
const DARK_SURFACES = [THEMES.keevah.dark.background!, THEMES.keevah.dark.card!, THEMES.keevah.dark.popover!];

// Same vectors as tests/test_brand_color.py.
describe("brand colours", () => {
  it("passes a dark navy unchanged for white text", () => {
    expect(forWhiteText("#1a3d7c")).toBe("#1a3d7c");
  });

  it("darkens yellow for white text, keeping its hue", () => {
    const out = forWhiteText("#ffd200");
    expect(contrast(out, "#ffffff")).toBeGreaterThanOrEqual(4.5);
    const d = Math.abs(toOklch(out)[2] - toOklch("#ffd200")[2]);
    expect(Math.min(d, 360 - d)).toBeLessThanOrEqual(3);
  });

  it("lightens navy for dark text", () => {
    expect(contrast(forDarkText("#1a3d7c"), "#14181d")).toBeGreaterThanOrEqual(4.5);
  });

  it("leaves yellow alone on dark", () => {
    expect(forDarkText("#ffd200")).toBe("#ffd200");
  });

  it("pins exact outputs", () => {
    expect(forWhiteText("#ffd200")).toBe("#846b00");
    expect(forWhiteText("#00c2ff")).toBe("#00779e");
    expect(forDarkText("#1a3d7c")).toBe("#648cd3");
    expect(forDarkText("#5b2a86")).toBe("#a878da");
    // gamut clipping: pure green is out of range once darkened, so chroma is reduced
    expect(forWhiteText("#00ff00")).toBe("#008200");
  });

  it("trims whitespace", () => {
    expect(normalise("  #ABC ")).toBe("#aabbcc");
  });

  it("normalises hex", () => {
    expect(normalise("#ABC")).toBe("#aabbcc");
    expect(normalise("#AbCdEf")).toBe("#abcdef");
    for (const bad of ["blue", "#12", "#ggg", "abcdef", ""]) expect(() => normalise(bad)).toThrow();
  });

  it.each(["#000000", "#ffffff", "#ff0000", "#00ff00", "#0000ff", "#ffd200"])("always gives readable #rrggbb for %s", (c) => {
    const w = forWhiteText(c);
    const d = forDarkText(c);
    expect(w).toMatch(/^#[0-9a-f]{6}$/);
    expect(d).toMatch(/^#[0-9a-f]{6}$/);
    expect(contrast(w, "#ffffff")).toBeGreaterThanOrEqual(4.5);
    expect(contrast(d, "#14181d")).toBeGreaterThanOrEqual(4.5);
  });

  it("keeps the light colour readable on the page ground too", () => {
    for (const c of ["#ffd200", "#00c2ff", "#00ff00"]) expect(contrast(forWhiteText(c), PAGE_GROUND)).toBeGreaterThanOrEqual(4.5);
  });

  it("pins the sidebar colours", () => {
    expect(forSidebar("#ffd200")).toBe("#695500");
    expect(forSidebar("#00c2ff")).toBe("#005e7e");
    expect(forSidebar("#00ff00")).toBe("#006700");
    expect(forSidebar("#1a3d7c")).toBe("#1a3d7c"); // already 7:1 with white
  });

  it.each(["#000000", "#ffffff", "#ff0000", "#00ff00", "#0000ff", "#ffd200"])("gives a sidebar with white text at 7:1 for %s, hue kept", (c) => {
    const out = forSidebar(c);
    expect(out).toMatch(/^#[0-9a-f]{6}$/);
    expect(contrast(out, "#ffffff")).toBeGreaterThanOrEqual(7);
    if (c !== "#000000" && c !== "#ffffff") {
      const d = Math.abs(toOklch(out)[2] - toOklch(c)[2]);
      expect(Math.min(d, 360 - d)).toBeLessThanOrEqual(3);
    }
  });
});

describe("dark brand colour", () => {
  it.each(["#1a3d7c", "#5b2a86", "#000000", "#262b33", "#ffd200"])("reads on every dark surface for %s", (c) => {
    const d = forDarkText(c);
    for (const surface of DARK_SURFACES) expect(contrast(d, surface)).toBeGreaterThanOrEqual(4.5);
  });
});


// --- readability on each theme's own surfaces (same vectors as tests/test_brand_color.py) ---

// [theme, colour, forWhiteText, forSidebar, forDarkText, accentLight, accentDark]
const PINNED: [string, string, string, string, string, string, string][] = [
  ["keevah", "#ffd200", "#846b00", "#695500", "#ffd200", "#ffd200", "#806800"],
  ["keevah", "#1a3d7c", "#1a3d7c", "#1a3d7c", "#648cd3", "#5c83c9", "#1a3d7c"],
  ["keevah", "#00c2ff", "#00779e", "#005e7e", "#00c2ff", "#00c2ff", "#007196"],
  ["corporate_blue", "#ffd200", "#876e00", "#695500", "#ffd200", "#ffd200", "#806800"],
  ["corporate_blue", "#1a3d7c", "#1a3d7c", "#1a3d7c", "#648cd3", "#5c83c9", "#1a3d7c"],
  ["corporate_blue", "#00c2ff", "#00779e", "#005e7e", "#00c2ff", "#00c2ff", "#007196"],
  ["emerald", "#ffd200", "#876e00", "#695500", "#ffd200", "#ffd200", "#806800"],
  ["emerald", "#1a3d7c", "#1a3d7c", "#1a3d7c", "#648cd3", "#5f86cc", "#1a3d7c"],
  ["emerald", "#00c2ff", "#00779e", "#005e7e", "#00c2ff", "#00c2ff", "#007196"],
  ["slate", "#ffd200", "#876e00", "#695500", "#ffd200", "#ffd200", "#7d6600"],
  ["slate", "#1a3d7c", "#1a3d7c", "#1a3d7c", "#6289cf", "#5980c5", "#1a3d7c"],
  ["slate", "#00c2ff", "#00779e", "#005e7e", "#00c2ff", "#00c2ff", "#007196"],
  ["sand", "#ffd200", "#846b00", "#695500", "#ffd200", "#ffd200", "#7d6600"],
  ["sand", "#1a3d7c", "#1a3d7c", "#1a3d7c", "#6289cf", "#5f86cc", "#1a3d7c"],
  ["sand", "#00c2ff", "#00779e", "#005e7e", "#00c2ff", "#00c2ff", "#007196"],
  ["high_contrast", "#ffd200", "#695500", "#504000", "#ffd200", "#ffd200", "#695500"],
  ["high_contrast", "#1a3d7c", "#1a3d7c", "#1a3d7c", "#769fe7", "#6d96dd", "#1a3d7c"],
  ["high_contrast", "#00c2ff", "#005e7e", "#004760", "#00c2ff", "#00c2ff", "#005e7e"],
];

describe("themed readability", () => {
  it.each(PINNED)("pins the outputs on %s for %s", (key, colour, white, sidebar, dark, accL, accD) => {
    expect([forWhiteText(colour, key), forSidebar(colour, key), forDarkText(colour, key), accentLight(colour, key), accentDark(colour, key)]).toEqual([
      white,
      sidebar,
      dark,
      accL,
      accD,
    ]);
  });

  it("defaults to the Keevah theme", () => {
    for (const c of ["#ffd200", "#1a3d7c", "#00c2ff"]) {
      expect(forWhiteText(c)).toBe(forWhiteText(c, "keevah"));
      expect(forSidebar(c)).toBe(forSidebar(c, "keevah"));
      expect(forDarkText(c)).toBe(forDarkText(c, "keevah"));
      expect(accentLight(c)).toBe(accentLight(c, "keevah"));
      expect(accentDark(c)).toBe(accentDark(c, "keevah"));
    }
  });

  it("darkens the sidebar on High Contrast until its quieter text reaches 7:1 too (same vectors as Python)", () => {
    // 80 % white over #695500 was 5.32:1, and over the red's sidebar 4.83:1.
    expect(forSidebar("#ffd200", "high_contrast")).toBe(SIDEBAR_HC_FFD200);
    expect(forSidebar("#e11d48", "high_contrast")).toBe(SIDEBAR_HC_E11D48);
    // Keevah's ratio is 4.5, which 7:1 white already gives the quieter text: part 1's values stand.
    expect(forSidebar("#ffd200")).toBe("#695500");
  });

  it("reaches 7:1 on High Contrast", () => {
    const w = forWhiteText("#1a3d7c", "high_contrast");
    expect(contrast(w, "#ffffff")).toBeGreaterThanOrEqual(7);
    expect(contrast(w, THEMES.high_contrast.light.background!)).toBeGreaterThanOrEqual(7);
    expect(contrast(forDarkText("#1a3d7c", "high_contrast"), "#000000")).toBeGreaterThanOrEqual(7);
  });

  it("adjusts the accent on Keevah", () => {
    const a = accentLight("#1a3d7c", "keevah");
    expect(contrast(a, "#16191d")).toBeGreaterThanOrEqual(4.5);
    const d = Math.abs(toOklch(a)[2] - toOklch("#1a3d7c")[2]);
    expect(Math.min(d, 360 - d)).toBeLessThanOrEqual(3);
    expect(contrast(accentDark("#ffd200", "keevah"), "#e8ebee")).toBeGreaterThanOrEqual(4.5);
    expect(accentLight("#eceee9", "keevah")).toBe("#eceee9");
  });

  it.each(THEME_KEYS)("reaches the ratio on every surface of %s", (key) => {
    const t = THEMES[key];
    const r = t.ratio;
    for (const c of ["#ffd200", "#00c2ff", "#00ff00", "#1a3d7c", "#000000", "#ffffff"]) {
      const w = forWhiteText(c, key);
      expect(contrast(w, "#ffffff")).toBeGreaterThanOrEqual(r);
      expect(contrast(w, t.light.background!)).toBeGreaterThanOrEqual(r);
      expect(contrast(w, t.light.card!)).toBeGreaterThanOrEqual(r);
      const d = forDarkText(c, key);
      for (const s of ["background", "card", "popover", "primary-foreground"]) expect(contrast(d, t.dark[s]!)).toBeGreaterThanOrEqual(r);
      expect(contrast(forSidebar(c, key), "#ffffff")).toBeGreaterThanOrEqual(Math.max(7, r));
      expect(contrast(accentLight(c, key), t.light["accent-foreground"]!)).toBeGreaterThanOrEqual(r);
      expect(contrast(accentDark(c, key), t.dark["accent-foreground"]!)).toBeGreaterThanOrEqual(r);
    }
  });
});
