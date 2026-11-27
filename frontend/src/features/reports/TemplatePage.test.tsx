import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { getActiveOrgId, setActiveOrgId } from "@/auth/active-org";
import { server } from "@/test/msw";
import { makeMe } from "@/test/render";
import { withCaps } from "@/test/caps";
import { makeSchedule, mockRecipients, mockSchedules } from "./schedules/test-utils";
import { DEFAULT_DEFINITION, type ReportRequest } from "./types";
import { filtersWith, makeReportResult, makeTemplate, mockCatalog, open, mockTemplate, mockTemplateDelete, mockTemplateExport,
  mockTemplatePatch, mockTemplateRun, stubSaving } from "./test-utils";

const settle = () => new Promise((resolve) => setTimeout(resolve, 60)); // lets a run that was going to be asked reach the server
const UNREADABLE_COPY = "This template's filters can't be used any more. Delete it, or save a new one from a ready-made report.";
const STALE_COPY = "Someone changed this template meanwhile. Reload it to see their changes.";

beforeEach(() => { mockCatalog(); mockSchedules([]); }); // the page lists the template's scheduled emails; most tests have none
afterEach(() => setActiveOrgId(null));

it("runs the template and shows its name as the title", async () => {
  mockTemplate(makeTemplate({ id: 12, name: "Weekly sales", report_key: "call_detail" }));
  const runs = mockTemplateRun(makeReportResult({ key: "call_detail", title: "Call detail" }));
  open();
  expect(await screen.findByRole("heading", { level: 1, name: "Weekly sales" })).toBeInTheDocument();
  await screen.findByRole("table", { name: "By department" });
  expect(runs[0]).toEqual({ page: 1, page_size: 50, sort: null, desc: true }); // no filters
  expect(screen.getByText("Call detail · 18–24 Nov 2026")).toBeInTheDocument();
});
it("opens in the template's saved order: the first run sends its sort and direction", async () => {
  mockTemplate(makeTemplate({ sort: "duration_seconds", desc: false }));
  const runs = mockTemplateRun(makeReportResult());
  open();
  await screen.findByRole("table", { name: "By department" });
  expect(runs[0]).toEqual({ page: 1, page_size: 50, sort: "duration_seconds", desc: false });
});
it("shows a colleague's template's filters read only, with how to change them", async () => {
  mockTemplate(makeTemplate({ is_owner: false, can_manage: false }));
  mockTemplateRun(makeReportResult());
  open();
  const chips = await screen.findByRole("list", { name: "Filters" });
  expect(await within(chips).findByText("Date: last 7 days")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Date:/ })).not.toBeInTheDocument();
  expect(screen.getByText("Clone this template to change its filters.")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Danger zone" })).not.toBeInTheDocument();
});
it("lets the owner change a filter, see it, and save it", async () => {
  mockTemplate(makeTemplate({ version: 3, sort: "started_at", desc: false }));
  const runs = mockTemplateRun(makeReportResult());
  const patches = mockTemplatePatch(makeTemplate({ version: 4 }));
  const { user } = open();
  await user.click(await screen.findByRole("button", { name: /^Date:/ }));
  expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("radio", { name: "Today" }));
  await waitFor(() => expect(runs).toHaveLength(2));
  expect((runs[1] as ReportRequest).filters.range).toBe("today");
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(patches).toHaveLength(1));
  expect(patches[0]).toMatchObject({ version: 3, filters: { range: "today" }, sort: "started_at", desc: false });
  expect(await screen.findByRole("status")).toHaveTextContent("Saved");
  expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
});
it("says the template changed meanwhile, and Reload fetches the current one", async () => {
  const asked = mockTemplate(makeTemplate({ version: 3 }));
  mockTemplateRun(makeReportResult());
  mockTemplatePatch({ status: 409, detail: STALE_COPY });
  const { user } = open();
  await user.click(await screen.findByRole("button", { name: /^Date:/ }));
  await user.click(screen.getByRole("radio", { name: "Today" }));
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText(STALE_COPY)).toBeInTheDocument();
  expect(asked).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Reload" }));
  await waitFor(() => expect(asked).toHaveLength(2));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument());
  expect(screen.queryByText(STALE_COPY)).not.toBeInTheDocument();
});
it("says the template is gone when it was deleted or unshared", async () => {
  mockTemplate({ status: 404 });
  const runs = mockTemplateRun(makeReportResult());
  open();
  expect(await screen.findByText("This template isn't here any more")).toBeInTheDocument();
  expect(screen.getByText("It may have been deleted, or it's no longer shared with you.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "All reports" })).toHaveAttribute("href", "/reports");
  await settle();
  expect(runs).toEqual([]);
});
it("says the template is gone when it disappears under an open page, and keeps no numbers", async () => {
  mockTemplate();
  mockTemplateRun(makeReportResult());
  const { user } = open();
  await user.click(await screen.findByRole("button", { name: /^Date:/ }));
  await screen.findByRole("table", { name: "By department" });
  mockTemplateRun({ status: 404, detail: "Template not found" });
  await user.click(screen.getByRole("radio", { name: "Today" })); // the next run finds it gone
  expect(await screen.findByText("This template isn't here any more")).toBeInTheDocument();
  expect(screen.queryByRole("table", { name: "By department" })).not.toBeInTheDocument();
  expect(screen.queryByText(/Couldn't load/)).not.toBeInTheDocument();
});
it("says why a template can't run, and doesn't run it", async () => {
  mockTemplate(makeTemplate({ problem: "This template names a department that no longer exists" }));
  const runs = mockTemplateRun(makeReportResult());
  open();
  expect(await screen.findByText("This template names a department that no longer exists")).toBeInTheDocument();
  expect(screen.getByText("Change its departments and save it.")).toBeInTheDocument();
  await screen.findByRole("button", { name: /^Date:/ }); // the chips are there to fix it with
  await settle();
  expect(runs).toEqual([]);
});
it("offers a template whose filters can't be read only the problem and Delete", async () => {
  const catalogAsked = mockCatalog();
  mockTemplate(makeTemplate({ filters: null, can_manage: true, problem: UNREADABLE_COPY }));
  const runs = mockTemplateRun(makeReportResult());
  const deleted = mockTemplateDelete();
  const { user } = open();
  expect(await screen.findByRole("alert")).toHaveTextContent(UNREADABLE_COPY);
  expect(screen.queryByText("Change its departments and save it.")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Date:/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Clear filters" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  await waitFor(() => expect(catalogAsked.length).toBeGreaterThan(0));
  await settle();
  expect(runs).toEqual([]);
  const zone = screen.getByRole("region", { name: "Danger zone" });
  await user.click(within(zone).getByRole("button", { name: "Delete template…" }));
  const dialog = screen.getByRole("alertdialog", { name: "Delete Weekly sales" });
  await user.type(within(dialog).getByLabelText("Type the template's name to confirm"), "Weekly sales");
  await user.click(within(dialog).getByRole("button", { name: "Delete template" }));
  await waitFor(() => expect(deleted).toEqual(["12"]));
  expect(await screen.findByText("Reports list")).toBeInTheDocument();
});
it("shows someone who can't manage an unreadable template the problem, and no Delete", async () => {
  mockTemplate(makeTemplate({ filters: null, can_manage: false, is_owner: false, problem: UNREADABLE_COPY }));
  mockTemplateRun(makeReportResult());
  open();
  expect(await screen.findByRole("alert")).toHaveTextContent(UNREADABLE_COPY);
  expect(screen.queryByRole("region", { name: "Danger zone" })).not.toBeInTheDocument();
});
it("hides Download while there are unsaved edits, and brings it back once they're saved", async () => {
  mockTemplate(makeTemplate({ version: 3 }));
  mockTemplateRun(makeReportResult());
  mockTemplatePatch(makeTemplate({ version: 4 }));
  const { user } = open();
  expect(await screen.findByRole("button", { name: "Download" })).toBeInTheDocument();
  await user.click(await screen.findByRole("button", { name: /^Date:/ }));
  await user.click(screen.getByRole("radio", { name: "Today" }));
  await screen.findByRole("button", { name: "Save changes" });
  expect(screen.queryByRole("button", { name: "Download" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByRole("button", { name: "Download" })).toBeInTheDocument();
});
it("says caller numbers are being prepared, hides Print and Download, and asks again every 15 seconds", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    mockTemplate(makeTemplate({ report_key: "top_callers", report_title: "Top and repeat callers" }));
    const runs = mockTemplateRun(makeReportResult({ key: "top_callers", title: "Top and repeat callers", cards: [], tables: [], preparing: true }));
    open();
    expect(await screen.findByRole("heading", { name: "Preparing caller numbers…" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Print" })).not.toBeInTheDocument();
    expect(runs).toHaveLength(1);
    mockTemplateRun(makeReportResult({ key: "top_callers", title: "Top and repeat callers" }));
    await vi.advanceTimersByTimeAsync(15_000);
    expect(await screen.findByRole("table", { name: "By department" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument();
  } finally { vi.useRealTimers(); }
});
it("says what an empty Top and repeat callers template means", async () => {
  mockTemplate(makeTemplate({ report_key: "top_callers" }));
  mockTemplateRun(makeReportResult({ key: "top_callers", heatmap: null, bars: null, tables: [] }));
  open();
  expect(await screen.findByText("No caller rang more than once in these dates")).toBeInTheDocument();
});
it("downloads through the template, without sending filters", async () => {
  mockTemplate(makeTemplate({ id: 12, sort: "started_at", desc: false }));
  mockTemplateRun(makeReportResult());
  const asked = mockTemplateExport();
  stubSaving();
  const { user } = open();
  await user.click(await screen.findByRole("button", { name: "Download" }));
  await user.click(screen.getByRole("menuitem", { name: "CSV" }));
  await waitFor(() => expect(asked).toHaveLength(1));
  expect(asked[0]).toEqual({ format: "csv", sort: "started_at", desc: false });
});

describe("Edit, for a custom report", () => {
  const STALE_DEFINITION = "This report uses a column that's no longer offered. Edit it to choose another.";
  const customTemplate = (overrides: Parameters<typeof makeTemplate>[0] = {}) =>
    makeTemplate({ report_key: "custom", report_title: "Custom report", definition: DEFAULT_DEFINITION, ...overrides });

  it("is offered to the owner who can build reports", async () => {
    mockTemplate(customTemplate());
    mockTemplateRun(makeReportResult({ key: "custom" }));
    open();
    expect(await screen.findByRole("link", { name: "Edit" })).toHaveAttribute("href", "/reports/t/12/edit");
  });
  it("is not offered for a ready-made template, to someone who can't manage it, or without Build", async () => {
    mockTemplateRun(makeReportResult());
    for (const [template, who] of [
      [makeTemplate({ report_key: "call_detail" }), makeMe("manager")],
      [customTemplate({ can_manage: false, is_owner: false }), makeMe("manager")],
      [customTemplate(), withCaps(makeMe("manager"), { remove: ["reports.build"] })],
    ] as const) {
      mockTemplate(template);
      const view = open(who);
      expect(await screen.findByRole("heading", { level: 1, name: "Weekly sales" })).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "Edit" })).not.toBeInTheDocument();
      view.unmount();
    }
  });
  it("stays when a column is no longer offered, with the problem said", async () => {
    mockTemplate(customTemplate({ problem: STALE_DEFINITION }));
    const runs = mockTemplateRun(makeReportResult({ key: "custom" }));
    open();
    expect(await screen.findByText(STALE_DEFINITION)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Edit" })).toHaveAttribute("href", "/reports/t/12/edit");
    expect(screen.queryByText("Change its departments and save it.")).not.toBeInTheDocument();
    await settle();
    expect(runs).toEqual([]);
  });
});

describe("scheduled emails", () => {
  const withSchedules = (list = [makeSchedule()]) => {
    mockSchedules(list);
    mockRecipients();
  };
  it("lists the template's scheduled emails and offers Schedule an email", async () => {
    mockTemplate(makeTemplate());
    mockTemplateRun(makeReportResult());
    withSchedules();
    const { user } = open();
    const section = await screen.findByRole("region", { name: "Scheduled emails" });
    expect(await within(section).findByText("Weekly on Monday at 08:00")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Schedule an email" }));
    expect(await screen.findByRole("dialog", { name: "Schedule an email" })).toBeInTheDocument();
  });
  it("offers no scheduling for fixed dates, or without Schedule reports", async () => {
    mockTemplate(makeTemplate({ filters: filtersWith({ range: "custom", date_from: "2026-11-01", date_to: "2026-11-07" }) }));
    mockTemplateRun(makeReportResult());
    withSchedules([]);
    open();
    await screen.findByRole("button", { name: "Clone…" });
    expect(screen.queryByRole("button", { name: "Schedule an email" })).not.toBeInTheDocument();
  });
  it("hides the section from someone who can't schedule", async () => {
    mockTemplate(makeTemplate());
    mockTemplateRun(makeReportResult());
    withSchedules();
    open(withCaps(makeMe("manager"), { remove: ["reports.schedule"] }));
    await screen.findByRole("button", { name: "Clone…" });
    expect(screen.queryByRole("region", { name: "Scheduled emails" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Schedule an email" })).not.toBeInTheDocument();
  });
});

describe("scheduled emails of a template that can no longer be scheduled", () => {
  it("still lists a paused schedule of an unreadable template, and lets it be deleted", async () => {
    mockTemplate(makeTemplate({ filters: null, problem: "This template's filters can't be used any more." }));
    mockSchedules([makeSchedule({ status: "paused", paused_reason: "unreadable", next_run_at: null })]);
    const deleted: string[] = [];
    server.use(http.delete("/api/report-schedules/:id", ({ params }) => {
      deleted.push(String(params.id));
      return new HttpResponse(null, { status: 204 });
    }));
    const { user } = open();
    const section = await screen.findByRole("region", { name: "Scheduled emails" });
    expect(await within(section).findByText(/can no longer be read/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Schedule an email" })).not.toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Delete…" }));
    await user.click(await screen.findByRole("button", { name: "Delete schedule" }));
    await waitFor(() => expect(deleted).toEqual(["3"]));
  });
  it("still lists the schedules of a template with fixed dates", async () => {
    mockTemplate(makeTemplate({ filters: filtersWith({ range: "custom", date_from: "2026-11-01", date_to: "2026-11-07" }) }));
    mockTemplateRun(makeReportResult());
    mockSchedules([makeSchedule({ status: "paused", paused_reason: "range", next_run_at: null })]);
    open();
    const section = await screen.findByRole("region", { name: "Scheduled emails" });
    expect(await within(section).findByText(/dates can't be sent on this schedule/)).toBeInTheDocument();
  });
});

describe("a link from an email", () => {
  it("keeps the link's dates gone once a manager has saved them", async () => {
    mockTemplate(makeTemplate({ version: 3 }));
    mockTemplateRun(makeReportResult());
    mockTemplatePatch(makeTemplate({ version: 4, filters: filtersWith({ range: "custom", date_from: "2026-11-01", date_to: "2026-11-07" }) }));
    mockSchedules([]);
    const { user, router } = open(makeMe("manager"), "/reports/t/12?range=custom&date_from=2026-11-01&date_to=2026-11-07");
    await user.click(await screen.findByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument());
    await settle();
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
    expect(router.state.location.search).toBe("");
  });
  it("shows the dates in the link as an unsaved view, and never saves them by itself", async () => {
    mockTemplate(makeTemplate({ version: 3 }));
    const runs = mockTemplateRun(makeReportResult());
    const patches = mockTemplatePatch(makeTemplate({ version: 4 }));
    mockSchedules([]);
    open(makeMe("manager"), "/reports/t/12?range=custom&date_from=2026-11-01&date_to=2026-11-07");
    await screen.findByRole("button", { name: "Save changes" });
    await waitFor(() => expect(runs).toHaveLength(1));
    expect((runs[0] as ReportRequest).filters).toMatchObject({ range: "custom", date_from: "2026-11-01", date_to: "2026-11-07" });
    expect(screen.queryByRole("button", { name: "Download" })).not.toBeInTheDocument(); // a download is the saved template
    await settle();
    expect(patches).toHaveLength(0);
  });
  it("ignores a range it doesn't know", async () => {
    mockTemplate(makeTemplate());
    const runs = mockTemplateRun(makeReportResult());
    mockSchedules([]);
    open(makeMe("manager"), "/reports/t/12?range=forever");
    await screen.findByRole("table", { name: "By department" });
    expect(runs[0]).toEqual({ page: 1, page_size: 50, sort: null, desc: true });
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  });
  it("sends a recipient the link's dates as a date-only override, never as filters", async () => {
    mockTemplate(makeTemplate({ is_owner: false, can_manage: false }));
    const runs = mockTemplateRun(makeReportResult());
    mockSchedules([]);
    open(makeMe("manager"), "/reports/t/12?range=custom&date_from=2026-11-01&date_to=2026-11-07");
    await screen.findByRole("table", { name: "By department" });
    expect(runs[0]).toEqual({ page: 1, page_size: 50, sort: null, desc: true,
      dates: { range: "custom", date_from: "2026-11-01", date_to: "2026-11-07" } });
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download" })).not.toBeInTheDocument(); // a download is the saved template
  });
  it("says the template isn't here when the link names an organisation the member isn't in", async () => {
    const asked = mockTemplate(makeTemplate());
    open(makeMe("manager"), "/reports/t/12?tenant_id=99");
    expect(await screen.findByText("This template isn't here any more")).toBeInTheDocument();
    expect(asked).toHaveLength(0);
  });
  it("switches a member to the organisation in the link when they belong to it", async () => {
    const two = makeMe("manager", {
      memberships: [
        { tenant_id: 7, tenant_name: "Acme Corp", role: "manager", role_name: "Manager", time_zone: "UTC", extension: null },
        { tenant_id: 8, tenant_name: "Beta Ltd", role: "manager", role_name: "Manager", time_zone: "UTC", extension: null },
      ],
    });
    const there = makeMe("manager", { tenant_id: 8, tenant_name: "Beta Ltd" });
    server.use(http.get("/auth/me", () => HttpResponse.json({ ...there, memberships: two.memberships })));
    mockTemplate(makeTemplate({ name: "Beta weekly" }));
    mockTemplateRun(makeReportResult());
    mockSchedules([]);
    open(two, "/reports/t/12?tenant_id=8");
    expect(await screen.findByRole("heading", { level: 1, name: "Beta weekly" })).toBeInTheDocument();
    expect(getActiveOrgId()).toBe(8);
  });
});
