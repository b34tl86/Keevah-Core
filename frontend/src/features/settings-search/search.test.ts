import { withCaps } from "@/test/caps";
import { makeMe } from "@/test/render";
import {
  MAX_RESULTS,
  normalise,
  searchSettings,
  settingHref,
  tenantInView,
  whereItLives,
  type Setting,
} from "./search";
import { SETTINGS } from "./index";

const RECEPTION = { page: "Reception settings", path: "/settings/reception", who: ["settings.view", "settings.reception"] as const, scoped: true };

const LIST: Setting[] = [
  { ...RECEPTION, label: "Subdomain", section: "Organisation", id: "org-subdomain", who: "operators" as const },
  { ...RECEPTION, label: "Ring a person for", section: "Call handling", id: "call-ring_seconds", words: ["transfer"] },
  { ...RECEPTION, label: "Time zone", section: "Opening hours", id: "time-zone", words: ["timezone"] },
  { ...RECEPTION, label: "Opening hours", id: "hours", words: ["business hours"] },
  { label: "SMTP username", page: "Email server", path: "/settings/email", id: "smtp-user", who: "operators" as const },
  { label: "SMTP password", page: "Email server", path: "/settings/email", id: "smtp-pwd", who: "operators" as const },
  { label: "Telephone", page: "My account", section: "Profile", path: "/account", id: "profile-phone", who: "everyone" as const },
  { label: "Securite", page: "My account", path: "/account", id: "x", who: "everyone" as const },
];

const labels = (results: Setting[]) => results.map((s) => s.label);

describe("normalise", () => {
  it("drops case and accents", () => {
    expect(normalise("Ça Été  Résumé")).toBe("ca ete  resume");
  });
});

describe("searchSettings", () => {
  it("matches the start of words, not the middle", () => {
    expect(labels(searchSettings(LIST, "ring", makeMe("admin")))).toEqual(["Ring a person for"]);
    expect(searchSettings(LIST, "erson", makeMe("admin"))).toEqual([]);
  });

  it("ignores case and accents on both sides", () => {
    expect(labels(searchSettings(LIST, "SÉCURITÉ", makeMe("viewer")))).toEqual(["Securite"]);
    expect(labels(searchSettings(LIST, "Téléphone", makeMe("viewer")))).toEqual(["Telephone"]);
  });

  it("needs every word typed, in any order", () => {
    expect(labels(searchSettings(LIST, "smtp pass", makeMe("super_admin")))).toEqual(["SMTP password"]);
    expect(labels(searchSettings(LIST, "password smtp", makeMe("super_admin")))).toEqual(["SMTP password"]);
  });

  it("finds a setting by its other words", () => {
    expect(labels(searchSettings(LIST, "business hours", makeMe("admin")))).toEqual(["Opening hours"]);
    expect(labels(searchSettings(LIST, "timezone", makeMe("admin")))).toEqual(["Time zone"]);
  });

  it("ranks the label's start, then a label word, then the section or page, then a synonym", () => {
    const list: Setting[] = [
      { ...RECEPTION, label: "Something else", words: ["hours"] },
      { ...RECEPTION, label: "Time zone", section: "Opening hours" },
      { ...RECEPTION, label: "Set opening hours" },
      { ...RECEPTION, label: "Hours", section: "Opening hours" },
    ];
    expect(labels(searchSettings(list, "hours", makeMe("admin")))).toEqual(["Hours", "Set opening hours", "Time zone", "Something else"]);
  });

  it("puts the label that is exactly what was typed before longer ones that start with it", () => {
    const list: Setting[] = [
      { ...RECEPTION, label: "Staff can dial outside numbers" },
      { ...RECEPTION, label: "Staff" },
    ];
    expect(labels(searchSettings(list, "staff", makeMe("admin")))).toEqual(["Staff", "Staff can dial outside numbers"]);
  });

  it("keeps page order among equals", () => {
    const list: Setting[] = [
      { ...RECEPTION, label: "Voice model" },
      { ...RECEPTION, label: "Receptionist voice" },
      { ...RECEPTION, label: "Another voice" },
    ];
    expect(labels(searchSettings(list, "voice", makeMe("admin")))).toEqual(["Voice model", "Receptionist voice", "Another voice"]);
  });

  it("returns at most twelve", () => {
    const many: Setting[] = Array.from({ length: 20 }, (_, i) => ({ ...RECEPTION, label: `Field ${i}` }));
    expect(searchSettings(many, "field", makeMe("admin"))).toHaveLength(MAX_RESULTS);
    expect(MAX_RESULTS).toBe(12);
  });

  it("only offers what the role can open", () => {
    expect(searchSettings(LIST, "subdomain", makeMe("admin"))).toEqual([]);
    expect(labels(searchSettings(LIST, "subdomain", makeMe("super_admin")))).toEqual(["Subdomain"]);
    expect(searchSettings(LIST, "ring", makeMe("viewer"))).toEqual([]);
    expect(searchSettings(LIST, "s", makeMe("viewer")).every((s) => s.path === "/account")).toBe(true);
  });

  it("gives nothing for nothing typed", () => {
    expect(searchSettings(LIST, "", makeMe("super_admin"))).toEqual([]);
    expect(searchSettings(LIST, "   ", makeMe("super_admin"))).toEqual([]);
    expect(searchSettings(LIST, " - ", makeMe("super_admin"))).toEqual([]);
  });
});

describe("where a setting lives and its address", () => {
  const ring = LIST[1]!;
  const smtp = LIST[4]!;

  it("names the page and section", () => {
    expect(whereItLives(ring)).toBe("Reception settings › Call handling");
    expect(whereItLives(smtp)).toBe("Email server");
  });

  it("carries the organisation on scoped pages only", () => {
    expect(settingHref(ring, 9)).toBe("/settings/reception?tenant_id=9#call-ring_seconds");
    expect(settingHref(ring, null)).toBe("/settings/reception#call-ring_seconds");
    expect(settingHref(smtp, 9)).toBe("/settings/email#smtp-user");
    expect(settingHref({ ...RECEPTION, label: "Users", path: "/settings/users" }, 3)).toBe("/settings/users?tenant_id=3");
  });

  it("reads the organisation in view", () => {
    expect(tenantInView("/settings/knowledge", "?tenant_id=9")).toBe(9);
    expect(tenantInView("/organisations/4", "")).toBe(4);
    expect(tenantInView("/organisations/4/calls", "")).toBe(4);
    expect(tenantInView("/settings/reception", "?tenant_id=abc")).toBeNull();
    expect(tenantInView("/", "")).toBeNull();
  });
});

describe("settings.staff", () => {
  it("finds the staff list for someone with it, and keeps the PIN and matching options to settings.departments", () => {
    const clerk = withCaps(makeMe("receptionist"), { add: ["settings.staff"] });
    const found = searchSettings(SETTINGS, "staff", clerk).filter((s) => s.path === "/settings/staff");
    expect(found.map((s) => s.label)).toContain("Staff");
    expect(found.map((s) => s.label)).not.toContain("Dial-out PIN");
    expect(found.map((s) => s.label)).not.toContain("Staff recognition");
    expect(searchSettings(SETTINGS, "staff", makeMe("receptionist")).filter((s) => s.path === "/settings/staff")).toEqual([]);
    expect(searchSettings(SETTINGS, "pin", makeMe("manager")).map((s) => s.label)).toContain("Dial-out PIN");
  });
});
