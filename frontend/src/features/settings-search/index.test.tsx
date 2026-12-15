import { waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ComponentType } from "react";
import { AccountPage } from "@/features/account/AccountPage";
import { ContactsPage } from "@/features/contacts/ContactsPage";
import { KnowledgePage } from "@/features/knowledge/KnowledgePage";
import { AppointmentsSettingsPage } from "@/features/appointments/AppointmentsSettingsPage";
import { BrandingPage } from "@/features/branding/BrandingPage";
import { AiModelsPage } from "@/features/platform/AiModelsPage";
import { BackupsPage } from "@/features/platform/BackupsPage";
import { EmailServerPage } from "@/features/platform/EmailServerPage";
import { CalendarAppsPage } from "@/features/platform/CalendarAppsPage";
import { SecurityPage } from "@/features/platform/SecurityPage";
import { FORM_PAGES } from "@/features/settings/pages";
import { SettingsPage } from "@/features/settings/SettingsPage";
import { SetupPage } from "@/features/setup/SetupPage";
import { PlatformUsagePage } from "@/features/usage/PlatformUsagePage";
import { mockAppointmentApi } from "@/features/appointments/test-utils";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderPage } from "@/test/render";
import { SETTINGS } from "./index";
import { searchSettings } from "./search";

const superMe = makeMe("super_admin");
const tenant = makeTenant();

/** Everything the pages below ask for, answered as their own tests answer it. */
function mockApi() {
  mockAppointmentApi();
  server.use(
    http.get("/api/tenants/:id/branding", () =>
      HttpResponse.json({
        allowed: true, brand_color: null, color_light: null, color_dark: null, color_sidebar: null, email_footer: null, logo_light_url: null,
        logo_dark_url: null, theme: "keevah", accent_color: null, sidebar_color: null, accent_light: null, accent_dark: null, font: "fira_sans",
        fonts: [], fonts_total_bytes: 0,
      }),
    ),
    http.get("/api/tenants", () => HttpResponse.json([tenant])),
    http.get("/api/tenants/:id", () => HttpResponse.json(tenant)),
    http.get("/api/board", () => HttpResponse.json({ generated_at: "2026-10-26T10:00:00", organisations: [] })),
    http.get("/api/tenants/:id/ai-notice", () =>
      HttpResponse.json({ enabled: true, text: "Hello.", is_default: true, audio_ready: true, problem: null }),
    ),
    http.get("/api/system/backups", () =>
      HttpResponse.json({ configured: true, last: null, next_run_at: null, keep: 14, copies: 3 }),
    ),
    http.get("/api/tenants/:id/setup", () =>
      HttpResponse.json({
        items: [{ key: "hours", label: "Opening hours set", done: false, required: false, link: "/settings/reception#hours", detail: null },
          { key: "pbx", label: "PBX connection tested", done: false, required: true, link: "/settings/reception#pbx", detail: null }],
        required_done: 0,
        required_total: 1,
      }),
    ),
    http.get("/api/tenants/:id/test-calls", () => HttpResponse.json([])),
    http.get("/api/tenants/:id/contacts", () => HttpResponse.json([])),
    http.get("/api/tenants/:id/caller-settings", () =>
      HttpResponse.json({ recognise_callers: true, recognise_days: 30, save_caller_contacts: true, country_code: "971" }),
    ),
    http.get("/api/tenants/:id/waiting-audio", () =>
      HttpResponse.json({ files: [], tracks: [], formats: ["wav"], max_bytes: 20971520, max_seconds: 600, message_max_seconds: 60, unrecorded: [] }),
    ),
    http.get("/api/system/backups/settings", () =>
      HttpResponse.json({
        location: { kind: "folder", path: "/srv/backups" },
        age_recipient: "age1example",
        schedule: { every: "day", at: "02:30", weekday: 0, monthday: 1, time_zone: "" },
        keep: { by: "count", count: 14, days: 30 },
        notify: { to: [], failures_only: true },
        source: "dashboard",
        configured: true,
      }),
    ),
    http.get("/api/system/backups/list", () => HttpResponse.json({ location: "the backup folder /srv/backups", items: [], error: null })),
    http.get("/api/system/backups/restore", () =>
      HttpResponse.json({ helper: "linux", staged: null, pending: false, last: null, max_upload_bytes: 1e10, chunk_bytes: 8e6 }),
    ),
    http.get("/api/knowledge", () =>
      HttpResponse.json({
        summary: { documents: 0, pages: 0, links: 0, notes: 0, last_change_at: null },
        sources: [],
        notes: [],
        questions: [],
        has_knowledge: false,
      }),
    ),
    http.get("/api/system/email-settings", () =>
      HttpResponse.json({
        smtp_host: "smtp.example.com",
        smtp_port: 587,
        smtp_username: "mailer",
        smtp_from_email: "no-reply@example.com",
        smtp_use_tls: true,
        has_smtp_password: true,
      }),
    ),
    http.get("/api/system/help-key", () => HttpResponse.json({ configured: false, source: null, last4: null })),
    http.get("/api/system/gemini-key", () => HttpResponse.json({ configured: true, source: "dashboard", last4: "abcd" })),
    http.get("/api/system/ai-models", () =>
      HttpResponse.json({ live_model: "gemini-3.8-live", summary_model: "gemini-3.5-flash", summary_fallback_model: null }),
    ),
    http.get("/api/system/usage", () =>
      HttpResponse.json({ month: "2026-10", currency: "USD", rate: null, rows: [], totals: { calls: 0, minutes: 0, estimated_cost: null } }),
    ),
    http.get("/api/system/ai-cost-rates", () =>
      HttpResponse.json({ currency: "USD", periods: [{ from_month: "2026-01", per_minute: 0.01, per_call: 0 }] }),
    ),
    http.get("/api/system/security-policy", () =>
      HttpResponse.json({
        lockout_threshold: 10,
        lockout_minutes: 15,
        password_min_length: 12,
        password_require_mix: true,
        access_minutes: 15,
        session_days: 7,
        require_two_step_for_admins: false,
      }),
    ),
    http.get("/auth/sessions", () => HttpResponse.json([])),
    http.get("/auth/two-step", () =>
      HttpResponse.json({ enabled: false, enrolled_at: null, recovery_codes_remaining: 0, required: false }),
    ),
    http.get("/auth/activity", () => HttpResponse.json([])),
  );
}

// Each page as a super admin sees it, so every entry (theirs is the widest set) can be checked.
const PAGES: Array<[path: string, page: ComponentType, address: string]> = [
  ["/settings/setup", SetupPage, "/settings/setup?tenant_id=7"],
  ...Object.values(FORM_PAGES).map(
    (p): [string, ComponentType, string] => [p.path, () => <SettingsPage page={p} />, `${p.path}?tenant_id=7`],
  ),
  ["/settings/knowledge", KnowledgePage, "/settings/knowledge?tenant_id=7"],
  ["/settings/appointments", AppointmentsSettingsPage, "/settings/appointments?tenant_id=7"],
  ["/settings/branding", BrandingPage, "/settings/branding?tenant_id=7"],
  ["/settings/contacts", ContactsPage, "/settings/contacts?tenant_id=7"],
  ["/settings/email", EmailServerPage, "/settings/email"],
  ["/settings/ai-models", AiModelsPage, "/settings/ai-models"],
  ["/settings/calendar-apps", CalendarAppsPage, "/settings/calendar-apps"],
  ["/settings/platform-usage", PlatformUsagePage, "/settings/platform-usage"],
  ["/settings/security", SecurityPage, "/settings/security"],
  ["/settings/backups", BackupsPage, "/settings/backups"],
  ["/account", AccountPage, "/account"],
];

describe("the list of settings", () => {
  it.each(PAGES)("every target on %s is on the page", async (path, Page, address) => {
    mockApi();
    renderPage(<Page />, { path: address, me: superMe });
    const targets = SETTINGS.filter((s) => s.path === path && s.id);
    expect(targets.length).toBeGreaterThan(0);
    await waitFor(
      () => expect(targets.filter((s) => !document.getElementById(s.id!)).map((s) => `${s.label} (#${s.id})`)).toEqual([]),
      { timeout: 4000 },
    );
  });

  it("only has targets on the pages above, or whole pages", () => {
    const checked = new Set(PAGES.map(([path]) => path));
    const unchecked = SETTINGS.filter((s) => s.id && !checked.has(s.path));
    expect(unchecked).toEqual([]);
  });

  it("has every page of the Settings menu", () => {
    const pages = new Set(SETTINGS.map((s) => s.path));
    for (const path of [
      "/settings/setup", ...Object.values(FORM_PAGES).map((p) => p.path), "/settings/knowledge", "/settings/appointments", "/settings/branding", "/settings/contacts",
      "/settings/members", "/settings/roles", "/settings/usage", "/settings/organisations", "/settings/email", "/settings/ai-models", "/settings/calendar-apps",
      "/settings/platform-usage", "/settings/security", "/settings/backups", "/account",
      "/settings/blocked-numbers", "/settings/platform-blocked-numbers",
      "/settings/webhooks", "/settings/api-tokens", "/settings/caller-data", "/settings/platform-usage", "/settings/security", "/settings/backups", "/account",
    ]) {
      expect(pages).toContain(path);
    }
    // The old single page is only a redirect now.
    expect(pages).not.toContain("/settings/reception");
  });

  it("finds every card of the organisation's settings, on the page it's on", async () => {
    const { SECTIONS } = await import("@/features/settings/settings-form");
    // A card with one field is found by that field.
    const onlyField: Record<string, string> = { fallback: "ai-fallback" };
    for (const section of SECTIONS) {
      const onPage = SETTINGS.filter((s) => s.path === FORM_PAGES[section.page].path);
      const alone = SECTIONS.filter((s) => s.page === section.page).length === 1;
      // By its own id, or, alone on its page, as the page itself.
      const found = onPage.some((s) => s.id === section.id || s.id === onlyField[section.id] || (alone && !s.id));
      expect(found, section.id).toBe(true);
    }
  });
});

describe("the words people use", () => {
  const first = (query: string, role: "admin" | "super_admin") => searchSettings(SETTINGS, query, makeMe(role))[0];

  it.each([
    ["voice", "admin", "Voice and greeting"],
    ["ring", "admin", "Ring a person for"],
    ["opening hours", "admin", "Opening hours"],
    ["transcript", "admin", "Include the transcript in summary emails"],
    ["SMTP", "super_admin", "SMTP host / server"],
    ["2-step", "admin", "Two-step sign-in"],
    ["password rules", "super_admin", "Passwords"],
    ["fallback", "admin", "Fallback extension"],
    ["staff", "admin", "Staff"],
    ["retention", "admin", "Data retention"],
    ["timezone", "admin", "Time zone"],
    ["email server", "super_admin", "Email server"],
    ["business hours", "admin", "Opening hours"],
    ["transfer", "admin", "Warm or cold transfer"],
    ["smtp password", "super_admin", "SMTP password"],
    ["outside numbers", "admin", "Staff can dial outside numbers through Keevah"],
    ["dial out", "admin", "Dial-out PIN"],
    ["PIN", "admin", "Dial-out PIN"],
    ["spam", "admin", "Blocked numbers"],
    ["unblock", "admin", "Blocked numbers"],
    ["contacts", "admin", "Contacts"],
    ["welcome back", "admin", "Returning callers"],
    ["outside line prefix", "admin", "Outside line prefix"],
    ["zapier", "admin", "Webhooks"],
    ["right to be forgotten", "admin", "Caller data requests"],
    ["api token", "admin", "API tokens"],
    ["theme", "admin", "Theme"],
    ["high contrast", "admin", "Theme"],
    ["font", "admin", "Typeface"],
    ["typeface", "admin", "Typeface"],
    ["upload font", "admin", "Typeface"],
    ["accent", "admin", "Accent"],
    ["sidebar colour", "admin", "Sidebar"],
  ] as const)("%s finds what it should for a %s", (query, role, label) => {
    expect(first(query, role)?.label).toBe(label);
  });

  it.each(["subdomain", "trunk", "SIP", "SMTP", "AI models", "danger", "organisation name"])(
    "an admin gets nothing for %s",
    (query) => {
      expect(searchSettings(SETTINGS, query, makeMe("admin"))).toEqual([]);
    },
  );

  it.each(["a", "s", "p", "e", "two"])("a viewer typing %s gets only My account", (query) => {
    const results = searchSettings(SETTINGS, query, makeMe("viewer"));
    expect(results.length).toBeGreaterThan(0);
    expect(results.every((s) => s.path === "/account")).toBe(true);
  });
});
