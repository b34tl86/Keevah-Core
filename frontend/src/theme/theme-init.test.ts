import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const code = readFileSync(
  resolve(__dirname, "../../public/theme-init.js"),
  "utf8",
);
const run = () => new Function(code)();
const style = () => document.getElementById("org-brand");

afterEach(() => {
  style()?.remove();
  localStorage.clear();
});

describe("theme-init.js branding", () => {
  it("applies the cached colours as the org-brand style", () => {
    localStorage.setItem(
      "ng:brand:last",
      JSON.stringify({
        tenantId: 7,
        color_light: "#1a5fb4",
        color_dark: "#78aeed",
      }),
    );
    run();
    const css = style()!.textContent!;
    expect(css).toContain(
      ":root:not(.dark){--primary:#1a5fb4;--sidebar:#1a5fb4;",
    );
    expect(css).toContain(
      ":root.dark{--primary:#78aeed;--primary-foreground:#14181d}",
    );
  });

  it("does nothing without a cache, or with a corrupt or malformed one", () => {
    run();
    expect(style()).toBeNull();
    localStorage.setItem("ng:brand:last", "{not json");
    run();
    expect(style()).toBeNull();
    localStorage.setItem(
      "ng:brand:last",
      JSON.stringify({
        color_light: "red;}body{display:none",
        color_dark: null,
      }),
    );
    run();
    expect(style()).toBeNull();
  });
});
