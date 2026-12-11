import { applyBranding } from "@/theme/branding";
import { isSigninPath, loginUrlFor, safeNext } from "./safe-next";

afterEach(() => localStorage.clear());
const here = { pathname: "/calls", search: "?a=1", hash: "" };
const remember = (s: string) => localStorage.setItem("ng:brand:last", JSON.stringify({ v: 2, tenantId: null, look: null, signin: s }));

describe("safeNext", () => {
  it.each(["/o/acme", "/O/acme/forgot-password", "/o", "/login", "/login/x", "/LOGIN"])("sends %s to /", (p) => {
    expect(safeNext(p)).toBe("/");
  });
  it("keeps an ordinary path and blocks off-site ones", () => {
    expect(safeNext("/calls?a=1")).toBe("/calls?a=1");
    expect(safeNext("//evil.com")).toBe("/");
    expect(safeNext("/other")).toBe("/other");
  });
});

describe("isSigninPath", () => {
  it.each(["/login", "/login/x", "/o", "/o/acme", "/O/Acme/x"])("is true for %s", (p) => expect(isSigninPath(p)).toBe(true));
  it.each(["/", "/org", "/overview", "/loginx", "/calls"])("is false for %s", (p) => expect(isSigninPath(p)).toBe(false));
});

describe("loginUrlFor", () => {
  it("goes to /login with next, or /o/<short> when remembered", () => {
    expect(loginUrlFor(here)).toBe("/login?next=%2Fcalls%3Fa%3D1");
    remember("acme");
    expect(loginUrlFor(here)).toBe("/o/acme?next=%2Fcalls%3Fa%3D1");
  });
  it("adds no next for a sign-in path or the root", () => {
    remember("acme");
    expect(loginUrlFor({ pathname: "/o/acme", search: "", hash: "" })).toBe("/o/acme");
    expect(loginUrlFor({ pathname: "/", search: "", hash: "" })).toBe("/o/acme");
    expect(loginUrlFor({ pathname: "/login", search: "?next=/x", hash: "" })).toBe("/o/acme");
    localStorage.clear();
    expect(loginUrlFor({ pathname: "/o/acme", search: "", hash: "" })).toBe("/login");
  });
  it("is unaffected by applyBranding of nothing", () => {
    applyBranding(null, null);
    expect(loginUrlFor(here)).toBe("/login?next=%2Fcalls%3Fa%3D1");
  });
});
