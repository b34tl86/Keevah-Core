import { contrast, DARK_SURFACES, forDarkText, forSidebar, forWhiteText, normalise, PAGE_GROUND, toOklch } from "./brand-color";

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
