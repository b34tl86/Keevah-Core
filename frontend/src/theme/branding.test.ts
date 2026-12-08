import { applyBranding, brandCss } from "./branding";

const brand = {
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

afterEach(() => {
  applyBranding(null, null);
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

  it("removes the style for null, and caches only while branded", () => {
    applyBranding(brand, 7);
    expect(JSON.parse(localStorage.getItem("ng:brand:last")!)).toEqual({
      tenantId: 7,
      color_light: "#1a5fb4",
      color_dark: "#78aeed",
      color_sidebar: "#164c90",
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
});
