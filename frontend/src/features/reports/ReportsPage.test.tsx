import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { routes as appRoutes } from "@/router";
import { withCaps } from "@/test/caps";
import { makeMe, renderRoutes } from "@/test/render";
import { ReportsPage } from "./ReportsPage";
import { makeTemplateSummary, mockCatalog, mockDownloads, mockShell, mockTemplateList } from "./test-utils";
import type { TemplateList } from "./templates";

const open = (me = makeMe("manager")) => renderRoutes([{ path: "/reports", element: <ReportsPage /> }], { path: "/reports", me });
const noTemplates: TemplateList = { mine: [], shared: [], share_options: null, can_build: true };

// The Downloads section asks for the list on every Reports page, so each test answers it (empty unless it says otherwise).
beforeEach(() => { mockDownloads([]); });

it("lists the ready-made reports in the server's order, each a link with its description", async () => {
  const asked = mockCatalog(); mockTemplateList(noTemplates);
  open();
  expect(await screen.findByRole("link", { name: /Department summary.*Calls and outcomes by department/ })).toHaveAttribute("href", "/reports/department_summary");
  expect(screen.getByRole("link", { name: /Top and repeat callers.*Callers who rang more than once/ })).toHaveAttribute("href", "/reports/top_callers");
  const ready = within(screen.getByRole("list", { name: "Ready-made" }));
  expect(ready.getAllByRole("link").map((a) => a.getAttribute("href")))
    .toEqual(["/reports/department_summary", "/reports/messages_and_missed", "/reports/put_through", "/reports/call_detail",
      "/reports/period_summary", "/reports/peak_hours", "/reports/top_callers", "/reports/caller_history",
      "/reports/spam_and_blocked", "/reports/staff_dial_out"]);
  expect(screen.getByRole("heading", { level: 1, name: "Reports" })).toBeInTheDocument();
  expect(asked[0]!.get("tenant_id")).toBe("7");
  expect(await screen.findByRole("heading", { level: 2, name: "Downloads" })).toBeInTheDocument();
});
it("says when the list couldn't load, and tries again", async () => {
  mockCatalog({ status: 500 }); mockTemplateList(noTemplates);
  const { user } = open();
  expect(await screen.findByText("Couldn't load the reports")).toBeInTheDocument();
  mockCatalog();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: /Call detail/ })).toBeInTheDocument();
});
it("is reached through the app's lazy route for a manager", async () => {
  mockCatalog(); mockShell(); mockTemplateList(noTemplates);
  renderRoutes(appRoutes, { me: makeMe("manager"), path: "/reports" });
  expect(await screen.findByRole("heading", { level: 1, name: "Reports" })).toBeInTheDocument();
});
it("is closed to someone without reports.view, and asks for nothing", async () => {
  const asked = mockCatalog(); mockShell(); const templates = mockTemplateList(noTemplates);
  renderRoutes(appRoutes, { me: makeMe("staff"), path: "/reports" });
  expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Reports" })).not.toBeInTheDocument();
  expect(asked).toEqual([]);
  expect(templates).toEqual([]);
});

it("lists ready-made reports, my templates and templates shared with me", async () => {
  mockCatalog();
  mockTemplateList({ mine: [makeTemplateSummary({ id: 12, name: "Weekly sales", shared_with: ["Billing", "Manager"] })],
    shared: [makeTemplateSummary({ id: 13, name: "Support week", is_owner: false, owner_name: "Ana Kaya" })],
    share_options: null, can_build: true });
  open();
  for (const name of ["Ready-made", "My templates", "Shared with me"]) expect(await screen.findByRole("heading", { level: 2, name })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Weekly sales.*Call detail · Shared with Billing, Manager/ })).toHaveAttribute("href", "/reports/t/12");
  expect(screen.getByRole("link", { name: /Support week.*From Ana Kaya/ })).toHaveAttribute("href", "/reports/t/13");
});
it("calls a private template Private, and shows the owner name the server sends", async () => {
  mockCatalog();
  mockTemplateList({ mine: [makeTemplateSummary({ name: "Mine" })],
    shared: [makeTemplateSummary({ id: 14, name: "Theirs", is_owner: false, owner_name: "A colleague" })],
    share_options: null, can_build: true });
  open();
  expect(await screen.findByRole("link", { name: /Mine.*Call detail · Private/ })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Theirs.*From A colleague/ })).toBeInTheDocument();
});
it("opens an operator's template in its organisation", async () => {
  mockCatalog();
  mockTemplateList({ mine: [], shared: [makeTemplateSummary({ id: 15, name: "Globex week", is_owner: false, tenant_id: 8 }),
    makeTemplateSummary({ id: 16, name: "All organisations", is_owner: false, tenant_id: null })], share_options: null, can_build: false });
  open(makeMe("super_admin"));
  expect(await screen.findByRole("link", { name: /Globex week/ })).toHaveAttribute("href", "/reports/t/15?tenant_id=8");
  expect(screen.getByRole("link", { name: /All organisations/ })).toHaveAttribute("href", "/reports/t/16");
});
it("says how to make a template when there are none", async () => {
  mockCatalog(); mockTemplateList(noTemplates);
  open();
  expect(await screen.findByText("No templates yet. Open a report, set its filters and choose Save as template.")).toBeInTheDocument();
  expect(screen.getByText("Nothing is shared with you yet.")).toBeInTheDocument();
});
it("hides My templates from someone who can't build and has none", async () => {
  mockCatalog(); mockTemplateList({ ...noTemplates, can_build: false });
  open();
  expect(await screen.findByText("Nothing is shared with you yet.")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { level: 2, name: "My templates" })).not.toBeInTheDocument();
});
it("keeps the ready-made list when templates can't load, and tries again", async () => {
  mockCatalog(); mockTemplateList({ status: 500 });
  const { user } = open();
  expect(await screen.findByText("Couldn't load your templates")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Call detail/ })).toBeInTheDocument();
  mockTemplateList(noTemplates);
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Nothing is shared with you yet.")).toBeInTheDocument();
  expect(screen.queryByText("Couldn't load your templates")).not.toBeInTheDocument();
});

it("opens at the Downloads section, scrolled to and focused, from /reports#downloads", async () => {
  mockCatalog(); mockTemplateList(noTemplates);
  const scrolled = vi.spyOn(Element.prototype, "scrollIntoView");
  renderRoutes([{ path: "/reports", element: <ReportsPage /> }], { path: "/reports#downloads", me: makeMe("manager") });
  const section = (await screen.findByRole("heading", { level: 2, name: "Downloads" })).closest("section")!;
  expect(section).toHaveAttribute("id", "downloads");
  await waitFor(() => expect(section).toHaveFocus());
  expect(scrolled.mock.contexts).toContain(section);
  scrolled.mockRestore();
});
it("shows the Downloads the server lists, and leaves the section out for someone who can't download", async () => {
  mockCatalog(); mockTemplateList(noTemplates);
  open(makeMe("manager", { active: { ...makeMe("manager").active!, capabilities: ["reports.view"] } }));
  expect(await screen.findByRole("link", { name: /Call detail/ })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Downloads" })).not.toBeInTheDocument();
});

it("offers New report to someone who can build reports, and not to anyone else", async () => {
  mockCatalog(); mockTemplateList(noTemplates);
  const first = open(withCaps(makeMe("manager"), { add: ["reports.build"] }));
  expect(await screen.findByRole("link", { name: "New report" })).toHaveAttribute("href", "/reports/new");
  first.unmount();
  open(withCaps(makeMe("manager"), { remove: ["reports.build"] }));
  expect(await screen.findByRole("heading", { level: 1, name: "Reports" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "New report" })).not.toBeInTheDocument();
});
