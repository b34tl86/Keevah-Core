import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { SettingsLayout } from "@/features/settings/SettingsLayout";
import { formPageRoutes } from "@/features/settings/page-routes";
import { routes as appRoutes } from "@/router";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { BoardRow } from "@/features/board/api";
import { knowledgeKeys } from "@/features/knowledge/api";
import { setupKeys } from "@/features/setup/api";
import { reportKeys } from "@/features/reports/api";
import { scheduleKeys } from "@/features/reports/schedules/api";
import { templateKeys } from "@/features/reports/templates";
import { systemKeys } from "@/features/system/api";
import type { AiNotice, BackupStatus, Me, Tenant } from "@/types/api";
import { TenantsPage } from "./TenantsPage";

// As in the app: an organisation's settings pages, inside the one Settings area with its organisation picker; the
// Danger zone is at the foot of Data retention. Organisations is the list.
const routes: RouteObject[] = [
  {
    path: "/settings",
    element: <SettingsLayout />,
    children: [
      ...formPageRoutes(),
      { path: "organisations", element: <TenantsPage /> },
    ],
  },
];

const NOTICE: AiNotice = { text: "Hello.", is_default: true, audio_ready: true, problem: null };
/** GET /api/system/backups: set up, with the default BACKUP_KEEP. */
const BACKUPS: BackupStatus = { configured: true, last: null, next_run_at: "2026-10-27T02:30:00", keep: 14, copies: 3 };

function boardRow(tenant: Tenant): BoardRow {
  return {
    id: tenant.id, name: tenant.name, is_active: tenant.is_active, receptionist_name: null, ai_voice: tenant.ai_voice,
    time_zone: "UTC", open: true, hours_set: false, reopens: null, hours_today: [], calls_today: 0,
    call_times_today: [], last_call_at: null, live_calls: 0, ai_problems_24h: 0, failed_emails_24h: 0,
  };
}

/** The organisations the API knows, as it answers the list, the board and each one; `backups`, the backup settings. */
function mockOrganisations(list: Tenant[], backups: () => Response = () => HttpResponse.json(BACKUPS)) {
  const asked: string[] = [];
  server.use(
    http.get("/api/tenants", () => {
      asked.push("list");
      return HttpResponse.json(list);
    }),
    http.get("/api/board", () => {
      asked.push("board");
      return HttpResponse.json({ generated_at: "2026-10-26T12:00:00", organisations: list.map(boardRow) });
    }),
    http.get("/api/tenants/:id", ({ params }) => {
      asked.push(`tenant ${String(params.id)}`);
      const tenant = list.find((t) => t.id === Number(params.id));
      return tenant ? HttpResponse.json(tenant) : HttpResponse.json({ detail: "Tenant not found" }, { status: 404 });
    }),
    http.get("/api/tenants/:id/ai-notice", () => HttpResponse.json(NOTICE)),
    http.get("/api/system/backups", backups),
  );
  return asked;
}

function renderEditView({ me = makeMe("super_admin"), path = "/settings/retention?tenant_id=7" }: { me?: Me; path?: string } = {}) {
  return renderRoutes(routes, { me, path });
}

const dangerZone = () => screen.findByRole("region", { name: "Danger zone" });

/** Opens an action's dialog from the zone, types the name and presses the danger button. */
async function confirmByName(
  user: ReturnType<typeof renderEditView>["user"],
  zone: HTMLElement,
  { open, name, confirm }: { open: string; name: string; confirm: string },
) {
  await user.click(within(zone).getByRole("button", { name: open }));
  const dialog = await screen.findByRole("alertdialog");
  await user.type(within(dialog).getByLabelText("Type the organisation's name to confirm"), name);
  await user.click(within(dialog).getByRole("button", { name: confirm }));
  return dialog;
}

const CLEAR = { open: "Clear history…", name: "Globex", confirm: "Clear history" };
const REMOVE = { open: "Remove organisation…", name: "Globex", confirm: "Remove organisation" };

/** Acme (on) and Globex (off, its edit view open), with Remove answered by `answer`; the API forgets on a 204/404. */
function mockRemovable(answer: () => Response = () => new HttpResponse(null, { status: 204 })) {
  const list = [makeTenant(), makeTenant({ id: 8, name: "Globex", subdomain: "globex", is_active: false })];
  const asked = mockOrganisations(list);
  server.use(
    http.post("/api/tenants/:id/remove", ({ params }) => {
      const response = answer();
      if (response.status === 204 || response.status === 404) list.splice(list.findIndex((t) => t.id === Number(params.id)), 1);
      return response;
    }),
  );
  return asked;
}

describe("Danger zone: who sees it", () => {
  it("is at the foot of a super admin's edit view, and never on an admin's own settings", async () => {
    mockOrganisations([makeTenant()]);
    renderEditView({ me: makeMe("admin"), path: "/settings/retention" });
    expect(await screen.findByRole("heading", { level: 1, name: "Data retention" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Danger zone" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Clear history/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove organisation/ })).not.toBeInTheDocument();
  });

  it("is only on Data retention for a super admin, not on the organisation's other pages", async () => {
    mockOrganisations([makeTenant()]);
    renderEditView({ path: "/settings/phone-system?tenant_id=7" });
    expect(await screen.findByLabelText("Organisation name")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Danger zone" })).not.toBeInTheDocument();
  });

  it("shows a super admin both actions with what each erases", async () => {
    mockOrganisations([makeTenant()]);
    renderEditView();

    const zone = await dangerZone();
    expect(within(zone).getByRole("heading", { name: "Danger zone" })).toBeInTheDocument();
    expect(
      within(zone).getByText(
        "Erase this organisation's calls, transcripts, messages, Couldn't answer questions, usage figures, test calls, report downloads and report templates that save a caller number. Its settings, users and knowledge stay. This can't be undone.",
      ),
    ).toBeInTheDocument();
    expect(
      within(zone).getByText(
        "Erase this organisation and everything about it: history, settings, users, knowledge documents. It can't be restored.",
      ),
    ).toBeInTheDocument();
    expect(within(zone).getByRole("button", { name: "Clear history…" })).toBeEnabled();
    // Last on the page: after the settings form, outside it, so nothing in it is saved with the form.
    const form = screen.getByRole("form", { name: "Data retention" });
    expect(form.contains(zone)).toBe(false);
    expect(form.compareDocumentPosition(zone) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("keeps Organisations behind the super-admin guard", async () => {
    const asked = mockOrganisations([makeTenant()]);
    server.use(http.get("/api/live-calls", () => HttpResponse.json([])));
    renderRoutes(appRoutes, { me: makeMe("admin"), path: "/settings/organisations" });

    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Organisations" })).not.toBeInTheDocument();
    expect(asked).not.toContain("list");
  });
});

describe("Danger zone: Remove organisation", () => {
  it("is disabled while the organisation is on, and says why", async () => {
    mockOrganisations([makeTenant({ is_active: true })]);
    renderEditView();

    const zone = await dangerZone();
    const remove = within(zone).getByRole("button", { name: "Remove organisation…" });
    expect(remove).toBeDisabled();
    expect(remove).toHaveAccessibleDescription("Switch the organisation off first.");
    expect(within(zone).getByText("Switch the organisation off first.")).toBeInTheDocument();
  });

  it("is offered once the organisation is off", async () => {
    mockOrganisations([makeTenant({ is_active: false })]);
    renderEditView();

    const zone = await dangerZone();
    expect(within(zone).getByRole("button", { name: "Remove organisation…" })).toBeEnabled();
    expect(within(zone).queryByText("Switch the organisation off first.")).not.toBeInTheDocument();
  });

  it("removes it, goes back to the list, says so, and drops it from every picker", async () => {
    const acme = makeTenant();
    const globex = makeTenant({ id: 8, name: "Globex", subdomain: "globex", is_active: false });
    const initech = makeTenant({ id: 9, name: "Initech", subdomain: "initech" });
    const list = [acme, globex, initech]; // by name, as the API sends them
    const asked = mockOrganisations(list);
    const bodies: unknown[] = [];
    server.use(
      http.post("/api/tenants/:id/remove", async ({ request, params }) => {
        bodies.push({ id: params.id, body: await request.json() });
        list.splice(list.findIndex((t) => t.id === Number(params.id)), 1);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user, router, queryClient } = renderEditView({ path: "/settings/retention?tenant_id=8" });
    // The group dashboard's By organisation table, and Globex's own dashboard, from earlier visits.
    const group = ["dashboard", "data", { range: "today" }, "all"];
    const own = ["dashboard", "data", { range: "today" }, 8];
    queryClient.setQueryData(group, {
      stats: { organisations: [acme, globex, initech].map((t) => ({ tenant_id: t.id })) },
      board: [acme, globex, initech].map(boardRow),
      live_calls: 0,
      server_status_visible: false,
    });
    queryClient.setQueryData(own, { stats: { organisations: [{ tenant_id: 8 }] }, board: [boardRow(globex)] });
    // A test call followed, and a link's pages opened, for Globex and for Acme.
    for (const key of [
      setupKeys.testCall(8, 40),
      knowledgeKeys.pages({ tenant_id: 8 }, 3),
      setupKeys.testCall(7, 41),
      knowledgeKeys.pages({ tenant_id: 7 }, 3),
    ]) {
      queryClient.setQueryData(key, { cached: true });
    }
    queryClient.setQueryData(templateKeys.list(7), { mine: [], shared: [] });
    queryClient.setQueryData(reportKeys.exports(8), []);
    queryClient.setQueryData(scheduleKeys.list(5, 7), []);
    const zone = await dangerZone();
    // An unsaved change doesn't hold it up: there's nothing left to save it to.
    await user.selectOptions(screen.getByLabelText("Keep call history for"), "90 days");
    asked.length = 0;

    await user.click(within(zone).getByRole("button", { name: "Remove organisation…" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Remove Globex for good?" });
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(dialog).toHaveTextContent(
      "This erases the organisation and everything about it: its history, settings, users and knowledge documents.",
    );
    expect(await within(dialog).findByText("Earlier nightly backups keep a copy until the last 14 backups have been replaced.")).toBeInTheDocument();
    const remove = within(dialog).getByRole("button", { name: "Remove organisation" });
    expect(remove).toBeDisabled();
    await user.type(within(dialog).getByLabelText("Type the organisation's name to confirm"), "Globex");
    await user.click(remove);

    const table = await screen.findByRole("table", { name: "Organisations" });
    expect(bodies).toEqual([{ id: "8", body: { confirm_name: "Globex" } }]);
    expect(router.state.location.pathname).toBe("/settings/organisations");
    expect(await screen.findByText("Globex was removed.")).toBeInTheDocument();
    expect(screen.queryByText("Discard unsaved changes?")).not.toBeInTheDocument();
    expect(within(table).queryByRole("row", { name: /Globex/ })).not.toBeInTheDocument();
    expect(within(table).getByRole("row", { name: /Initech/ })).toBeInTheDocument();
    expect(asked).toContain("list"); // asked again, not only edited in place

    // The list names no organisation; the settings picker had Globex and now offers only the others (Reception
    // settings opens the first by itself).
    expect(router.state.location.search).toBe("");
    const pickers = screen.getAllByRole("combobox", { name: "Organisation" });
    for (const picker of pickers) {
      expect(within(picker).getAllByRole("option").map((o) => o.textContent)).toEqual([
        "Choose an organisation",
        "Acme Corp",
        "Initech",
      ]);
    }
    expect(screen.queryByRole("option", { name: /Globex/ })).not.toBeInTheDocument();

    // The group dashboard's table drops it at once; its own pages are forgotten.
    const groupData = queryClient.getQueryData<{ board: BoardRow[]; stats: { organisations: Array<{ tenant_id: number }> } }>(group);
    expect(groupData?.board.map((r) => r.id)).toEqual([7, 9]);
    expect(groupData?.stats.organisations.map((o) => o.tenant_id)).toEqual([7, 9]);
    expect(queryClient.getQueryData(own)).toBeUndefined();
    expect(queryClient.getQueryData(["tenants", "detail", 8])).toBeUndefined();
    expect(queryClient.getQueryData(setupKeys.testCall(8, 40))).toBeUndefined();
    expect(queryClient.getQueryData(knowledgeKeys.pages({ tenant_id: 8 }, 3))).toBeUndefined();
    // The template lists are asked again: a removed organisation's templates are gone.
    expect(queryClient.getQueryState(templateKeys.list(7))?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(reportKeys.exports(8))?.isInvalidated).toBe(true); // and its downloads
    expect(queryClient.getQueryState(scheduleKeys.list(5, 7))?.isInvalidated).toBe(true); // and its schedules
    // Nobody else's.
    expect(queryClient.getQueryData(setupKeys.testCall(7, 41))).toEqual({ cached: true });
    expect(queryClient.getQueryData(knowledgeKeys.pages({ tenant_id: 7 }, 3))).toEqual({ cached: true });
  });

  it("asks again about unsaved changes when Back returns to the list it landed on", async () => {
    mockRemovable();
    const { user, router } = renderEditView({ path: "/settings/retention?tenant_id=8" });
    await confirmByName(user, await dangerZone(), REMOVE);
    await screen.findByRole("table", { name: "Organisations" });

    // Another organisation's settings, edited, then the browser's Back to the list.
    await act(() => router.navigate("/settings/receptionist?tenant_id=7"));
    await user.type(await screen.findByLabelText("Receptionist name"), "Sarah");
    await act(() => router.navigate(-1));

    expect(await screen.findByRole("alertdialog", { name: "Discard unsaved changes?" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/receptionist");
  });

  it("takes a 404 as done: the server finished after the page had stopped waiting", async () => {
    mockRemovable(() => HttpResponse.json({ detail: "Tenant not found" }, { status: 404 }));
    const { user, router } = renderEditView({ path: "/settings/retention?tenant_id=8" });
    await confirmByName(user, await dangerZone(), REMOVE);

    const table = await screen.findByRole("table", { name: "Organisations" });
    expect(router.state.location.pathname).toBe("/settings/organisations");
    expect(await screen.findByText("Globex was removed.")).toBeInTheDocument();
    expect(within(table).queryByRole("row", { name: /Globex/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Globex/ })).not.toBeInTheDocument();
  });

  it.each([
    ["Clear history", CLEAR, "clear-history"],
    ["Remove", REMOVE, "remove"],
  ] as const)("%s: too many tries or no connection land in the dialog's alert", async (_action, action, route) => {
    let failure = () => HttpResponse.json({ detail: "Rate limit exceeded. Try again later." }, { status: 429 });
    mockRemovable();
    server.use(http.post(`/api/tenants/:id/${route}`, () => failure()));
    const { user, router } = renderEditView({ path: "/settings/retention?tenant_id=8" });

    const dialog = await confirmByName(user, await dangerZone(), action);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Rate limit exceeded. Try again later.");
    const field = within(dialog).getByLabelText("Type the organisation's name to confirm");
    expect(field).toHaveAttribute("aria-invalid", "false"); // not about the name
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/retention");

    failure = () => HttpResponse.error();
    await user.click(within(dialog).getByRole("button", { name: action.confirm }));
    await waitFor(() =>
      expect(within(dialog).getByRole("alert")).toHaveTextContent(
        "Can't reach the server. Check your connection and try again.",
      ),
    );
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
  });

  it("shows the API's refusal in the dialog when it was switched back on meanwhile", async () => {
    const globex = makeTenant({ id: 8, name: "Globex", subdomain: "globex", is_active: false });
    const list = [globex];
    mockOrganisations(list);
    server.use(
      http.post("/api/tenants/:id/remove", () => {
        list[0] = { ...globex, is_active: true }; // someone switched it back on in another tab
        return HttpResponse.json({ detail: "Switch the organisation off first." }, { status: 409 });
      }),
    );
    const { user, router } = renderEditView({ path: "/settings/retention?tenant_id=8" });
    const zone = await dangerZone();

    await user.click(within(zone).getByRole("button", { name: "Remove organisation…" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Remove Globex for good?" });
    await user.type(within(dialog).getByLabelText("Type the organisation's name to confirm"), "Globex");
    await user.click(within(dialog).getByRole("button", { name: "Remove organisation" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Switch the organisation off first.");
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/retention");

    // The page catches up: once the dialog closes, Remove is off again and says why, where focus lands.
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(within(zone).getByRole("button", { name: "Remove organisation…" })).toBeDisabled());
    await waitFor(() => expect(within(zone).getByText("Switch the organisation off first.")).toHaveFocus());
  });
});

const CLEARED = { erased: { calls: 1204, questions: 3, usage_hours: 48, test_calls: 1, dead_letters: 0, report_templates: 0, report_downloads: 0 } };

describe("Danger zone: the confirm dialog", () => {
  it("a name ending in s takes only an apostrophe", async () => {
    mockOrganisations([makeTenant({ name: "Harbourline Logistics" })]);
    const { user } = renderEditView();
    const zone = await dangerZone();
    await user.click(within(zone).getByRole("button", { name: "Clear history…" }));
    expect(await screen.findByRole("alertdialog", { name: "Clear Harbourline Logistics' history?" })).toBeInTheDocument();
  });

  it("starts on Cancel and keeps the danger button off until the exact name is typed", async () => {
    mockOrganisations([makeTenant()]);
    const { user } = renderEditView();
    const zone = await dangerZone();

    await user.click(within(zone).getByRole("button", { name: "Clear history…" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Clear Acme Corp's history?" });
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(dialog).toHaveTextContent(
      "Its calls, transcripts, messages, Couldn't answer questions, usage figures, test calls, report downloads and report templates that save a caller number are erased for good; its settings, users and knowledge stay.",
    );
    expect(dialog).toHaveTextContent("On its setup checklist, “Test call completed” goes back to “To do”.");
    expect(await within(dialog).findByText("Earlier nightly backups keep a copy until the last 14 backups have been replaced.")).toBeInTheDocument();

    const field = within(dialog).getByLabelText("Type the organisation's name to confirm");
    const clear = within(dialog).getByRole("button", { name: "Clear history" });
    // Said again as the button is reached: what goes.
    expect(clear).toHaveAccessibleDescription(
      "Its calls, transcripts, messages, Couldn't answer questions, usage figures, test calls, report downloads and report templates that save a caller number are erased for good; its settings, users and knowledge stay.",
    );
    expect(clear).toBeDisabled();
    await user.type(field, "acme corp");
    expect(clear).toBeDisabled(); // case counts
    await user.clear(field);
    await user.type(field, "Acme Cor");
    expect(clear).toBeDisabled();
    await user.type(field, "p  ");
    expect(clear).toBeEnabled(); // spaces around it don't
  });

  it("closes on Escape, back on the button that opened it, and starts empty next time", async () => {
    mockOrganisations([makeTenant()]);
    const { user } = renderEditView();
    const zone = await dangerZone();
    const open = within(zone).getByRole("button", { name: "Clear history…" });

    await user.click(open);
    const dialog = await screen.findByRole("alertdialog", { name: "Clear Acme Corp's history?" });
    await user.type(within(dialog).getByLabelText("Type the organisation's name to confirm"), "Acme Corp");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    await waitFor(() => expect(open).toHaveFocus());

    await user.click(open);
    const again = await screen.findByRole("alertdialog", { name: "Clear Acme Corp's history?" });
    expect(within(again).getByLabelText("Type the organisation's name to confirm")).toHaveValue("");
  });
});

describe("Danger zone: Clear history", () => {
  it("sends the typed name, announces what went and refreshes the organisation's figures", async () => {
    const asked = mockOrganisations([makeTenant()]);
    const bodies: unknown[] = [];
    server.use(
      http.post("/api/tenants/:id/clear-history", async ({ request, params }) => {
        bodies.push({ id: params.id, body: await request.json() });
        return HttpResponse.json(CLEARED);
      }),
    );
    const { user, queryClient } = renderEditView();
    const zone = await dangerZone();
    // What the dashboard, call logs, usage pages and the setup checklist hold from earlier visits.
    const earlier: ReadonlyArray<readonly unknown[]> = [
      ["dashboard", "data", { range: "today" }, 7],
      ["dashboard", "data", { range: "today" }, "all"],
      ["call-logs", "list", {}, 1, 25],
      ["usage", "organisation", 7],
      ["setup", "checklist", 7],
      ["setup", "test-calls", 7],
      ["knowledge", "overview", 7],
      [...templateKeys.list(7)],
      [...reportKeys.exports(7)],
      [...scheduleKeys.list(5, 7)],
    ];
    for (const key of earlier) queryClient.setQueryData(key, { cached: true });
    await waitFor(() => expect(asked).toEqual(expect.arrayContaining(["board", "tenant 7"])));
    asked.length = 0;

    await user.click(within(zone).getByRole("button", { name: "Clear history…" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Clear Acme Corp's history?" });
    await user.type(within(dialog).getByLabelText("Type the organisation's name to confirm"), "Acme Corp");
    await user.click(within(dialog).getByRole("button", { name: "Clear history" }));

    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(bodies).toEqual([{ id: "7", body: { confirm_name: "Acme Corp" } }]);
    expect(await within(zone).findByRole("status")).toHaveTextContent(
      "Cleared: 1,204 calls, 3 questions, 48 hours of usage and 1 test call.",
    );
    await waitFor(() => expect(within(zone).getByRole("button", { name: "Clear history…" })).toHaveFocus());
    for (const key of earlier) expect(queryClient.getQueryState(key)?.isInvalidated, JSON.stringify(key)).toBe(true);
    // On screen now: the organisation itself and the board behind the picker (its calls today) are asked again.
    await waitFor(() => expect(asked).toEqual(expect.arrayContaining(["board", "tenant 7"])));
  });

  it("names unsaved call records too, when there were any", async () => {
    mockOrganisations([makeTenant()]);
    server.use(
      http.post("/api/tenants/:id/clear-history", () =>
        HttpResponse.json({ erased: { calls: 1, questions: 0, usage_hours: 1, test_calls: 0, dead_letters: 2, report_templates: 0, report_downloads: 0 } }),
      ),
    );
    const { user } = renderEditView();
    const zone = await dangerZone();

    await user.click(within(zone).getByRole("button", { name: "Clear history…" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.type(within(dialog).getByLabelText("Type the organisation's name to confirm"), "Acme Corp{Enter}");

    expect(await within(zone).findByText(
      "Cleared: 1 call, 0 questions, 1 hour of usage, 0 test calls and 2 unsaved call records.",
    )).toBeInTheDocument();
  });

  it("shows a wrong name under the field and keeps the dialog open", async () => {
    mockOrganisations([makeTenant()]);
    server.use(
      http.post("/api/tenants/:id/clear-history", () =>
        HttpResponse.json({ detail: "Type the organisation's name exactly to confirm." }, { status: 422 }),
      ),
    );
    const { user } = renderEditView();
    const zone = await dangerZone();

    await user.click(within(zone).getByRole("button", { name: "Clear history…" }));
    const dialog = await screen.findByRole("alertdialog");
    const field = within(dialog).getByLabelText("Type the organisation's name to confirm");
    await user.type(field, "Acme Corp");
    await user.click(within(dialog).getByRole("button", { name: "Clear history" }));

    expect(await within(dialog).findByText("Type the organisation's name exactly to confirm.")).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveAccessibleDescription("Type the organisation's name exactly to confirm.");
    expect(field).toHaveFocus();
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(screen.queryByText(/^Cleared:/)).not.toBeInTheDocument();

    // Editing the name takes the refusal away.
    await user.type(field, "{Backspace}p");
    expect(within(dialog).queryByText("Type the organisation's name exactly to confirm.")).not.toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "false");
  });

  it("sends one request however often it's confirmed", async () => {
    mockOrganisations([makeTenant()]);
    let calls = 0;
    let answer: () => void = () => {};
    server.use(
      http.post("/api/tenants/:id/clear-history", async () => {
        calls += 1;
        await new Promise<void>((resolve) => (answer = resolve));
        return HttpResponse.json(CLEARED);
      }),
    );
    const { user } = renderEditView();
    const zone = await dangerZone();

    await user.click(within(zone).getByRole("button", { name: "Clear history…" }));
    const dialog = await screen.findByRole("alertdialog");
    const field = within(dialog).getByLabelText("Type the organisation's name to confirm");
    await user.type(field, "Acme Corp{Enter}{Enter}");
    const clear = within(dialog).getByRole("button", { name: "Clear history" });
    await user.click(clear);
    expect(clear).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toBeDisabled();
    await user.keyboard("{Escape}"); // nothing is cut off half-way
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();

    answer();
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(calls).toBe(1);
  });
});

describe("Danger zone: what earlier backups keep", () => {
  /** Waits for the page's backup settings request to end as `status`, then reads each dialog's note about backups. */
  async function backupNotes(
    { user, queryClient }: ReturnType<typeof renderEditView>,
    status: "success" | "error",
  ) {
    const zone = await dangerZone();
    await waitFor(() => expect(queryClient.getQueryState(systemKeys.backups)?.status).toBe(status));
    const notes: string[] = [];
    for (const open of ["Clear history…", "Remove organisation…"]) {
      await user.click(within(zone).getByRole("button", { name: open }));
      const dialog = await screen.findByRole("alertdialog");
      notes.push(within(dialog).getByText(/backup/).textContent ?? "");
      await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
      await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    }
    return notes;
  }

  it.each([
    [7, "Earlier nightly backups keep a copy until the last 7 backups have been replaced."],
    [1, "Earlier nightly backups keep a copy until the last backup has been replaced."],
  ])("says how many backups keep a copy, from the server's setting (%i)", async (keep, note) => {
    mockOrganisations([makeTenant({ is_active: false })], () => HttpResponse.json({ ...BACKUPS, keep }));
    expect(await backupNotes(renderEditView(), "success")).toEqual([note, note]);
  });

  it("says so when backups aren't set up", async () => {
    mockOrganisations([makeTenant({ is_active: false })], () =>
      HttpResponse.json({ configured: false, last: null, next_run_at: null, keep: 14, copies: 0 }),
    );
    const note = "Nightly backups aren't set up, so no backup keeps a copy.";
    expect(await backupNotes(renderEditView(), "success")).toEqual([note, note]);
  });

  it("says it without a number when the backup settings couldn't be read", async () => {
    mockOrganisations([makeTenant({ is_active: false })], () =>
      HttpResponse.json({ detail: "The server hit a problem." }, { status: 500 }),
    );
    const note = "Earlier nightly backups, if any, keep a copy until they're replaced.";
    expect(await backupNotes(renderEditView(), "error")).toEqual([note, note]);
  });
});

describe("Danger zone: report templates", () => {
  it("names the report templates that went, when there were any", async () => {
    mockOrganisations([makeTenant()]);
    server.use(
      http.post("/api/tenants/:id/clear-history", () =>
        HttpResponse.json({ erased: { calls: 1, questions: 0, usage_hours: 1, test_calls: 0, dead_letters: 0, report_templates: 2, report_downloads: 0 } }),
      ),
    );
    const { user } = renderEditView();
    const zone = await dangerZone();

    await user.click(within(zone).getByRole("button", { name: "Clear history…" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.type(within(dialog).getByLabelText("Type the organisation's name to confirm"), "Acme Corp{Enter}");

    expect(await within(zone).findByText(
      "Cleared: 1 call, 0 questions, 1 hour of usage, 0 test calls and 2 report templates.",
    )).toBeInTheDocument();
  });
});

describe("Danger zone: report downloads", () => {
  it("names the report downloads that went, when there were any", async () => {
    mockOrganisations([makeTenant()]);
    server.use(
      http.post("/api/tenants/:id/clear-history", () =>
        HttpResponse.json({ erased: { calls: 1, questions: 0, usage_hours: 1, test_calls: 0, dead_letters: 0, report_templates: 0, report_downloads: 3 } }),
      ),
    );
    const { user } = renderEditView();
    const zone = await dangerZone();

    await user.click(within(zone).getByRole("button", { name: "Clear history…" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.type(within(dialog).getByLabelText("Type the organisation's name to confirm"), "Acme Corp{Enter}");

    expect(await within(zone).findByText(
      "Cleared: 1 call, 0 questions, 1 hour of usage, 0 test calls and 3 report downloads.",
    )).toBeInTheDocument();
  });
});
