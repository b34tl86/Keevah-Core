import { contrast, forDarkText, forWhiteText, normalise, toOklch } from "./brand-color";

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
});
