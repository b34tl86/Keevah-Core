import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { ACTIVE_ORG_KEY, setActiveOrgId } from "@/auth/active-org";
import { brandCss } from "./branding";

const code = readFileSync(resolve(__dirname, "../../public/theme-init.js"), "utf8");
const run = () => new Function(code)();
const style = () => document.getElementById("org-brand");
const cached = { tenantId: 7, color_light: "#1a5fb4", color_dark: "#78aeed", color_sidebar: "#164c90" };
const cache = (value: unknown) => localStorage.setItem("ng:brand:last", JSON.stringify(value));

afterEach(() => {
  style()?.remove();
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

  it.each(["/login", "/forgot-password", "/welcome", "/set-password", "/login/"])("never brands the sign-in page %s", (path) => {
    setActiveOrgId(7);
    cache(cached);
    window.history.replaceState(null, "", path);
    run();
    expect(style()).toBeNull();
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
