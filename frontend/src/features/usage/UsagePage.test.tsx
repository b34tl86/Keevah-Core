import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { SettingsLayout } from "@/features/settings/SettingsLayout";
import { setupKeys } from "@/features/setup/api";
import { routes as appRoutes } from "@/router";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { Me, Tenant, UsageMonth } from "@/types/api";
import { UsagePage } from "./UsagePage";

// As in the app: the page lives inside the one Settings area, with its menu.
const routes: RouteObject[] = [
  {
    path: "/settings",
    element: <SettingsLayout />,
    children: [
      { path: "usage", element: <UsagePage /> },
      { path: "setup", element: <p>Setup page</p> },
      { path: "reception", element: <p>Reception page</p> },
      { path: "organisations", element: <p>Organisations page</p> },
      { path: "platform-usage", element: <p>Platform usage page</p> },
    ],
  },
];

/** Twelve months, newest first, as the API sends them: October 2026 back to November 2025. */
const TWELVE: UsageMonth[] = [
  { month: "2026-10", calls: 1234, minutes: 2345 },
  { month: "2026-09", calls: 980, minutes: 1990 },
  ...Array.from({ length: 10 }, (_, i) => ({ month: i < 8 ? `2026-0${8 - i}` : `2025-${12 - (i - 8)}`, calls: 0, minutes: 0 })),
];

/** Answers the page's requests; returns each usage request's query. */
function mockUsage({ months = TWELVE, tenant = makeTenant() }: { months?: UsageMonth[]; tenant?: Tenant } = {}) {
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("/api/usage", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ months });
    }),
    http.get("/api/tenants", () => HttpResponse.json([tenant])),
    http.get("/api/tenants/:id", () => HttpResponse.json(tenant)),
    http.get("/api/board", () => HttpResponse.json({ generated_at: "2026-10-26T10:00:00", organisations: [] })),
  );
  return asked;
}

const renderUsage = (me: Me = makeMe("admin"), path = "/settings/usage") => renderRoutes(routes, { me, path });

describe("Usage (one organisation)", () => {
  it("org usage shows 12 months of calls and minutes, no cost", async () => {
    const asked = mockUsage();
    renderUsage();

    expect(await screen.findByRole("heading", { level: 1, name: "Usage" })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Calls and minutes by month" });
    expect(within(table).getAllByRole("columnheader").map((th) => th.textContent)).toEqual(["Month", "Calls", "Minutes"]);
    const [, ...rows] = within(table).getAllByRole("row");
    expect(rows).toHaveLength(12);
    const cells = (row: HTMLElement) => [
      within(row).getByRole("rowheader").textContent,
      ...within(row).getAllByRole("cell").map((td) => td.textContent),
    ];
    expect(cells(rows[0]!)).toEqual(["October 2026 so far", "1,234", "2,345"]);
    expect(cells(rows[1]!)).toEqual(["September 2026", "980", "1,990"]);
    expect(cells(rows[11]!)).toEqual(["November 2025", "0", "0"]);
    expect(screen.getByText("This month so far: 1,234 calls and 2,345 minutes.")).toBeInTheDocument();
    // What an organisation pays the AI is the operator's business: no cost, rate or currency anywhere.
    expect(screen.queryByText(/cost|estimate|USD|rate/i)).not.toBeInTheDocument();
    expect(asked.map((q) => q.get("tenant_id"))).toEqual(["7"]);
    expect(screen.getByRole("link", { name: "Usage" })).toHaveAttribute("aria-current", "page");
  });

  it("a super admin's usage names the organisation and points to the cost page", async () => {
    const asked = mockUsage({ tenant: makeTenant({ id: 9, name: "Globex" }) });
    const { user } = renderUsage(makeMe("super_admin"), "/settings/usage?tenant_id=9");

    await screen.findByRole("table", { name: "Calls and minutes by month" });
    expect(asked.map((q) => q.get("tenant_id"))).toEqual(["9"]);
    expect(screen.getByText(/months follow Globex's time zone/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "More about Usage" }));
    const note = screen.getByText(/The AI cost of every organisation's calls is on/);
    expect(within(note).getByRole("link", { name: "AI cost" })).toHaveAttribute("href", "/settings/platform-usage");
  });

  it("a name ending in s takes only an apostrophe", async () => {
    mockUsage();
    renderUsage(makeMe("admin", { tenant_name: "Harbourline Logistics" }));
    await screen.findByRole("table", { name: "Calls and minutes by month" });
    expect(screen.getByText(/months follow Harbourline Logistics' time zone/)).toBeInTheDocument();
  });

  it("viewer has no Usage menu item", async () => {
    const asked = mockUsage();
    server.use(http.get("/api/live-calls", () => HttpResponse.json([])));
    renderRoutes(appRoutes, { me: makeMe("viewer"), path: "/settings/usage" });

    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Usage" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Setup" })).not.toBeInTheDocument();
    expect(asked).toEqual([]);
  });
});

describe("Settings menu", () => {
  it("groups the organisation's pages by job, Platform after them, AI cost after AI models", async () => {
    mockUsage();
    renderUsage(makeMe("super_admin"), "/settings/usage?tenant_id=7");

    const nav = await screen.findByRole("navigation", { name: "Settings" });
    // Every page, folded groups included.
    expect(within(nav).getAllByRole("link", { hidden: true }).map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Setup", "/settings/setup?tenant_id=7"],
      ["Branding", "/settings/branding?tenant_id=7"],
      ["Voice and greeting", "/settings/receptionist?tenant_id=7"],
      ["AI notice", "/settings/ai-notice?tenant_id=7"],
      ["Knowledge", "/settings/knowledge?tenant_id=7"],
      ["Appointments", "/settings/appointments?tenant_id=7"],
      ["Opening hours", "/settings/hours?tenant_id=7"],
      ["Call timing", "/settings/call-timing?tenant_id=7"],
      ["Waiting audio", "/settings/waiting-audio?tenant_id=7"],
      ["Departments", "/settings/departments?tenant_id=7"],
      ["Staff directory", "/settings/staff?tenant_id=7"],
      ["Dialling out", "/settings/dial-out?tenant_id=7"],
      ["Contacts", "/settings/contacts?tenant_id=7"],
      ["Blocked numbers", "/settings/blocked-numbers?tenant_id=7"],
      ["Email summaries", "/settings/email-summaries?tenant_id=7"],
      ["Data retention", "/settings/retention?tenant_id=7"],
      ["Usage", "/settings/usage?tenant_id=7"],
      ["Members", "/settings/members?tenant_id=7"],
      ["Roles & permissions", "/settings/roles?tenant_id=7"],
      ["Phone system", "/settings/phone-system?tenant_id=7"],
      ["Webhooks", "/settings/webhooks?tenant_id=7"],
      ["API tokens", "/settings/api-tokens?tenant_id=7"],
      ["Caller data requests", "/settings/caller-data?tenant_id=7"],
      ["Organisations", "/settings/organisations"],
      ["Accounts", "/settings/accounts"],
      ["Email server", "/settings/email"],
      ["AI models", "/settings/ai-models"],
      ["Calendar apps", "/settings/calendar-apps"],
      ["AI cost", "/settings/platform-usage"],
      ["Blocked numbers", "/settings/platform-blocked-numbers"],
      ["Sign-in security", "/settings/security"],
      ["Backups", "/settings/backups"],
      ["Version", "/settings/version"],
      ["My account", "/account"],
    ]);
    for (const group of ["Organisation", "Receptionist", "Routing", "Alerts and records", "Access", "Integrations", "Privacy", "Platform", "You"]) {
      expect(within(nav).getByRole("group", { name: group })).toBeInTheDocument();
    }
  });

  it("an admin has Setup and Usage, and no Platform group", async () => {
    mockUsage();
    renderUsage();

    const nav = await screen.findByRole("navigation", { name: "Settings" });
    expect(within(nav).getAllByRole("link", { hidden: true }).map((a) => a.textContent)).toEqual([
      "Setup",
      "Branding",
      "Voice and greeting",
      "AI notice",
      "Knowledge",
      "Appointments",
      "Opening hours",
      "Call timing",
      "Waiting audio",
      "Departments",
      "Staff directory",
      "Dialling out",
      "Contacts",
      "Blocked numbers",
      "Email summaries",
      "Data retention",
      "Usage",
      "Members",
      "Roles & permissions",
      "Phone system",
      "Webhooks",
      "API tokens",
      "Caller data requests",
      "My account",
    ]);
    expect(within(nav).queryByText("Platform")).not.toBeInTheDocument();
  });

  it("says beside Setup how many required steps are done, until they all are", async () => {
    mockUsage();
    let done = 2;
    server.use(
      http.get("/api/tenants/:id/setup", () => HttpResponse.json({ items: [], required_done: done, required_total: 6 })),
    );
    const { unmount } = renderUsage();

    const nav = await screen.findByRole("navigation", { name: "Settings" });
    const setup = within(nav).getByRole("link", { name: /^Setup/ });
    await waitFor(() => expect(setup).toHaveTextContent(/^Setup\s*2 of 6 required steps done$/));
    unmount();

    done = 6;
    mockUsage();
    const { queryClient } = renderUsage();
    const again = within(await screen.findByRole("navigation", { name: "Settings" })).getByRole("link", { name: /^Setup/ });
    await waitFor(() => expect(queryClient.getQueryData(setupKeys.checklist(7))).toBeDefined());
    expect(again).toHaveTextContent(/^Setup$/);
  });

  it("switching organisation keeps a super admin on Usage", async () => {
    mockUsage();
    server.use(http.get("/api/tenants", () => HttpResponse.json([makeTenant(), makeTenant({ id: 9, name: "Globex" })])));
    const { user, router } = renderUsage(makeMe("super_admin"), "/settings/usage?tenant_id=7");
    await screen.findByRole("table", { name: "Calls and minutes by month" });

    await user.selectOptions(screen.getAllByLabelText("Organisation")[0]!, "Globex");
    expect(router.state.location.pathname).toBe("/settings/usage");
    expect(router.state.location.search).toBe("?tenant_id=9");
  });
});
