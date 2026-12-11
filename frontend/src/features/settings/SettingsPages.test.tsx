// The organisation's settings as a page per job: the menu's groups, old links, Setup's progress, and a save stopped by
// a setting on another page.
import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { withCaps } from "@/test/caps";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { Setup, Tenant, TenantUpdate } from "@/types/api";
import { resetWidth, setWidth } from "@/test/width";
import { formPageRoutes } from "./page-routes";
import { SettingsHome, SettingsLayout, settingsPages } from "./SettingsLayout";

const routes: RouteObject[] = [
  {
    path: "/settings",
    element: <SettingsLayout />,
    children: [...formPageRoutes(), { path: "setup", element: <p>Setup page</p> }],
  },
];

function mockApi({ tenant = makeTenant(), setup }: { tenant?: Tenant; setup?: Setup } = {}) {
  const puts: TenantUpdate[] = [];
  server.use(
    http.get("/api/tenants", () => HttpResponse.json([tenant])),
    http.get("/api/tenants/:id", () => HttpResponse.json(tenant)),
    http.put("/api/tenants/:id", async ({ request }) => {
      const body = (await request.json()) as TenantUpdate;
      puts.push(body);
      return HttpResponse.json({ ...tenant, ...body });
    }),
    http.get("/api/tenants/:id/ai-notice", () =>
      HttpResponse.json({ enabled: true, text: "Hello.", is_default: true, audio_ready: true, problem: null }),
    ),
    http.get("/api/tenants/:id/setup", () =>
      HttpResponse.json(setup ?? { items: [], required_done: 2, required_total: 6 }),
    ),
  );
  return { puts };
}

describe("Settings: a page per job", () => {
  it("groups the pages by what someone came to do", async () => {
    mockApi();
    renderRoutes(routes, { me: makeMe("super_admin"), path: "/settings/hours?tenant_id=7" });

    const nav = await screen.findByRole("navigation", { name: "Settings" });
    // Each group is a labelled group of links, so screen readers name it.
    const groups = within(nav).getAllByRole("group").map((g) => g.getAttribute("aria-labelledby"));
    const names = groups.map((id) => document.getElementById(id!)!.textContent);
    expect(names).toEqual([
      "Organisation", "Receptionist", "Routing", "Alerts and records", "Access", "Integrations", "Privacy", "Platform", "You",
    ]);
    const receptionist = within(nav).getByRole("group", { name: "Receptionist" });
    expect(within(receptionist).getByRole("link", { name: "Opening hours" })).toHaveAttribute("aria-current", "page");
    // Only the current page's group carries the marker.
    expect(nav.querySelectorAll("[role=group] > :first-child > span.bg-wayfinding")).toHaveLength(1);
    expect(receptionist.querySelector("button > span.bg-wayfinding")).not.toBeNull();
  });

  it("folds every group but the current page's, one open at a time", async () => {
    mockApi();
    const { user } = renderRoutes(routes, { me: makeMe("super_admin"), path: "/settings/hours?tenant_id=7" });
    const nav = await screen.findByRole("navigation", { name: "Settings" });

    const receptionist = within(nav).getByRole("button", { name: "Receptionist" });
    const routing = within(nav).getByRole("button", { name: "Routing" });
    expect(receptionist).toHaveAttribute("aria-expanded", "true");
    expect(routing).toHaveAttribute("aria-expanded", "false");
    // A folded group's pages are hidden from screen readers and the tab order.
    expect(within(nav).queryByRole("link", { name: "Departments" })).toBeNull();
    // Organisation isn't folded: Setup is always there.
    expect(within(nav).getByRole("link", { name: /^Setup/ })).toBeInTheDocument();

    await user.click(routing);
    expect(routing).toHaveAttribute("aria-expanded", "true");
    expect(receptionist).toHaveAttribute("aria-expanded", "false");
    expect(within(nav).getByRole("link", { name: "Departments" })).toHaveAttribute(
      "href",
      "/settings/departments?tenant_id=7",
    );
    expect(within(nav).queryByRole("link", { name: "Opening hours" })).toBeNull();

    // Going to a page opens its group.
    await user.click(within(nav).getByRole("link", { name: "Departments" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Departments" })).toBeInTheDocument();
    expect(routing).toHaveAttribute("aria-expanded", "true");
    await user.click(routing);
    expect(routing).toHaveAttribute("aria-expanded", "false");
  });

  it("puts Report attachments on the email page for whoever may edit email summaries, and saves the lines", async () => {
    const { puts } = mockApi();
    const { user, unmount } = renderRoutes(routes, { me: makeMe("owner"), path: "/settings/email-summaries" });

    const card = await screen.findByRole("region", { name: "Report attachments" });
    const box = within(card).getByLabelText("Allowed email domains");
    expect(card).toHaveTextContent("Leave it empty to send links only.");
    await user.type(box, "Harbour.ae");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0]).toMatchObject({ report_attachment_domains: ["Harbour.ae"] });
    unmount();

    // A Manager can't edit email summaries, so there is no such page for them.
    renderRoutes(routes, { me: makeMe("manager"), path: "/settings/email-summaries" });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
    expect(screen.queryByText("Report attachments")).toBeNull();
  });

  it("shows Setup's progress until the required steps are done", async () => {
    mockApi();
    const { unmount } = renderRoutes(routes, { path: "/settings/hours" });
    await screen.findByRole("heading", { level: 1, name: "Opening hours" });
    const nav = screen.getByRole("navigation", { name: "Settings" });
    const setupLink = within(nav).getByRole("link", { name: /^Setup/ });
    await waitFor(() => expect(setupLink).toHaveTextContent("Setup2 of 6 required steps done"));
    unmount();

    mockApi({ setup: { items: [], required_done: 6, required_total: 6 } });
    renderRoutes(routes, { path: "/settings/hours" });
    const done = await screen.findByRole("navigation", { name: "Settings" });
    await screen.findByRole("heading", { level: 1, name: "Opening hours" });
    await new Promise((resolve) => setTimeout(resolve, 50)); // the checklist has answered
    expect(within(done).getByRole("link", { name: /^Setup/ })).toHaveTextContent(/^Setup$/);
  });

  it("opens an old Reception settings link on the page that has the setting now", async () => {
    mockApi();
    const { router } = renderRoutes(routes, { path: "/settings/reception#call-ring_seconds" });

    expect(await screen.findByRole("heading", { level: 1, name: "Call timing" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/call-timing");
    expect(router.state.location.hash).toBe("#call-ring_seconds");
  });

  it("opens Voice and greeting for an old link that names no setting, keeping the organisation", async () => {
    mockApi();
    const { router } = renderRoutes(routes, { me: makeMe("super_admin"), path: "/settings/reception?tenant_id=7" });

    expect(await screen.findByRole("heading", { level: 1, name: "Voice and greeting" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/receptionist");
    expect(router.state.location.search).toBe("?tenant_id=7");
  });

  it("says which page needs fixing when a setting there stops the save", async () => {
    // Saved before the rule: a fallback extension that isn't digits, which the Departments page shows.
    const { puts } = mockApi({ tenant: makeTenant({ ai_fallback_extension: "front desk" }) });
    const { user } = renderRoutes(routes, { path: "/settings/call-timing" });

    const ring = await screen.findByLabelText("Ring a person for");
    await user.clear(ring);
    await user.type(ring, "30");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your changes weren't saved");
    expect(alert).toHaveTextContent("A setting on another page needs fixing first: Departments.");
    expect(within(alert).getByRole("link", { name: "Departments" })).toHaveAttribute("href", "/settings/departments");
    expect(puts).toEqual([]);

    // It's fixed there; the edit here is still waiting.
    await waitFor(() => expect(screen.getByLabelText("Ring a person for")).toHaveValue("30"));
  });
});

describe("on phones", () => {
  const homeRoutes: RouteObject[] = [
    {
      path: "/settings",
      element: <SettingsLayout />,
      children: [{ index: true, element: <SettingsHome /> }, ...formPageRoutes(), { path: "setup", element: <p>Setup page</p> }],
    },
  ];
  beforeEach(() => setWidth(375));
  afterEach(() => resetWidth());

  it("lists the pages by group, with the search and no menu", async () => {
    mockApi();
    renderRoutes(homeRoutes, { me: makeMe("owner"), path: "/settings" });

    expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Search settings" })).toBeInTheDocument();
    for (const name of ["Receptionist", "Routing", "Access"]) {
      expect(screen.getByRole("heading", { level: 2, name })).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: "Opening hours" })).toHaveAttribute("href", "/settings/hours");
    expect(screen.getByRole("link", { name: "Members" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Settings page")).toBeNull();
    expect(screen.queryByRole("navigation", { name: "Settings" })).toBeNull();
    expect(screen.queryByRole("link", { name: "My account" })).toBeNull();
  });

  it("goes straight to the one page someone can open", async () => {
    mockApi();
    const me = withCaps(makeMe("viewer"), { add: ["settings.staff"] });
    expect(settingsPages(me).map((p) => p.path)).toEqual(["/settings/staff"]);
    renderRoutes(homeRoutes, { me, path: "/settings" });

    expect(await screen.findByRole("heading", { level: 1, name: "Staff directory" })).toBeInTheDocument();
  });

  it("opens the Staff page for someone who may only choose who calls can be emailed to", async () => {
    mockApi();
    const me = withCaps(makeMe("viewer"), { add: ["settings.sharing"] });
    expect(settingsPages(me).map((p) => p.path)).toEqual(["/settings/staff"]);
    renderRoutes(routes, { me, path: "/settings/staff" });

    expect(await screen.findByRole("region", { name: "Who calls can be emailed to" })).toBeInTheDocument();
  });

  it("keeps a super admin's organisation on the list and on the way back", async () => {
    mockApi();
    const { user } = renderRoutes(homeRoutes, { me: makeMe("super_admin"), path: "/settings?tenant_id=7" });

    expect(await screen.findByRole("link", { name: "Opening hours" })).toHaveAttribute("href", "/settings/hours?tenant_id=7");
    await user.click(screen.getByRole("link", { name: "Opening hours" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Opening hours" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings?tenant_id=7");
  });

  it("asks before the back link drops unsaved changes", async () => {
    mockApi();
    const { user } = renderRoutes(homeRoutes, { me: makeMe("owner"), path: "/settings/departments" });

    const fallback = await screen.findByRole("textbox", { name: "Fallback extension" });
    await user.type(fallback, "9");
    await user.click(screen.getByRole("link", { name: "Settings" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Discard unsaved changes?" });
    await user.click(within(dialog).getByRole("button", { name: "Keep editing" }));
    expect(screen.getByRole("textbox", { name: "Fallback extension" })).toHaveValue(fallback.getAttribute("value") ?? (fallback as HTMLInputElement).value);
    expect(screen.queryByRole("heading", { level: 2, name: "Receptionist" })).toBeNull();
  });

  it("keeps the list when a super admin switches organisation on it", async () => {
    mockApi();
    server.use(http.get("/api/tenants", () => HttpResponse.json([makeTenant({ id: 7, name: "Acme" }), makeTenant({ id: 8, name: "Globex" })])));
    const { user, router } = renderRoutes(homeRoutes, { me: makeMe("super_admin"), path: "/settings?tenant_id=7" });

    const picker = await screen.findByRole("combobox", { name: /organisation/i });
    await user.selectOptions(picker, await screen.findByRole("option", { name: "Globex" }));
    expect(router.state.location.pathname).toBe("/settings");
    expect(router.state.location.search).toBe("?tenant_id=8");
  });

  it("has no back link on the only page someone can open, and one when there are two", async () => {
    mockApi();
    const one = withCaps(makeMe("viewer"), { add: ["settings.staff"] });
    const first = renderRoutes(homeRoutes, { me: one, path: "/settings/staff" });
    await screen.findByRole("heading", { level: 1, name: "Staff directory" });
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    first.unmount();

    renderRoutes(homeRoutes, { me: makeMe("owner"), path: "/settings/hours" });
    await screen.findByRole("heading", { level: 1, name: "Opening hours" });
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
  });

  it("still redirects at 1024 px, with the menu", async () => {
    resetWidth();
    setWidth(1024);
    mockApi();
    renderRoutes(homeRoutes, { me: makeMe("owner"), path: "/settings" });

    expect(await screen.findByRole("heading", { level: 1, name: "Voice and greeting" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Settings" })).toBeInTheDocument();
  });
});
