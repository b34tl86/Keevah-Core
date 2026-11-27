import { screen, waitFor, within } from "@testing-library/react";
import { useParams } from "react-router";
import { beforeEach, describe, expect, it } from "vitest";
import { routes as appRoutes } from "@/router";
import { withCaps } from "@/test/caps";
import { makeMe, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import { makeReportResult, makeTemplate, mockCatalog, mockReport, mockShell, mockTemplate, mockTemplatePatch, mockTemplateSave } from "../test-utils";
import { templateKeys, type ReportTemplate } from "../templates";
import { DEFAULT_DEFINITION, type CustomDefinition, type ReportResult } from "../types";
import { DEFAULT_FILTERS } from "../useReportFilters";
import { BuilderPage } from "./BuilderPage";

function TemplateStub() {
  return <p>Template {useParams().id}</p>;
}

const manager = makeMe("manager");
/** The builder at `path`, for a manager (who holds reports.build), with the template page as a stub to land on. */
const open = (path: string, me: Me = manager) =>
  renderRoutes(
    [
      { path: "/reports/new", element: <BuilderPage /> },
      { path: "/reports/t/:id/edit", element: <BuilderPage /> },
      { path: "/reports/t/:id", element: <TemplateStub /> },
      { path: "/reports", element: <p>Reports list</p> },
    ],
    { path, me },
  );
const custom = (overrides: Partial<ReportResult> = {}) => makeReportResult({ key: "custom", title: "Custom report", ...overrides });
const HOUR_REFUSAL = "Group by hour works for up to 31 days. Choose fewer days or group by day.";

beforeEach(() => { mockCatalog(); });

it("previews the definition as it changes, waiting for a pause", async () => {
  const runs = mockReport(custom());
  const { user } = open("/reports/new");
  expect(await screen.findByRole("heading", { level: 1, name: "New report" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 2, name: "Preview" })).toBeInTheDocument();
  await waitFor(() => expect(runs).toHaveLength(1));
  expect(runs[0]!.key).toBe("custom");
  expect(runs[0]!.body).toEqual({ filters: DEFAULT_FILTERS, definition: DEFAULT_DEFINITION, page: 1, page_size: 50, sort: null, desc: true });

  await user.selectOptions(screen.getByRole("combobox", { name: "Group by" }), "department");
  await user.selectOptions(screen.getByRole("combobox", { name: "Add a column" }), "department");
  await waitFor(() => expect(runs.at(-1)!.body.definition!.group_by).toBe("department"));
  // The two changes came within the pause, so they were asked for once.
  expect(runs).toHaveLength(2);
  expect(runs[1]!.body.definition!.columns.at(-1)).toEqual({ field: "department", label: null });
  expect(runs[1]!.body.filters).toEqual(DEFAULT_FILTERS);
  expect(await screen.findByRole("table", { name: "By department" })).toBeInTheDocument();
});

describe("what the preview spends", () => {
  // A page of calls whose cells show the formats: a name, a date and a length.
  const calls = () => custom({
    tables: [{ key: "calls", title: "Calls", total: null, total_rows: 1, page: 1, page_size: 50, groups: [],
      columns: [
        { key: "started_at", label: "Date and time", kind: "datetime", sortable: true },
        { key: "caller_name", label: "Caller name", kind: "text", sortable: true },
        { key: "duration_seconds", label: "Length", kind: "duration", sortable: true },
      ],
      rows: [{ started_at: "2026-11-24T10:05:00", caller_name: "Ana", duration_seconds: 65 }] }],
    formats: { date: "d mmm yyyy", duration: "m:ss" },
  });
  const pause = () => new Promise((resolve) => setTimeout(resolve, 600));

  it("shows a column's name, the page and the formats at once, without running the report again", async () => {
    const runs = mockReport(calls());
    const { user } = open("/reports/new");
    const preview = screen.getByRole("region", { name: "Preview" });
    expect(await within(preview).findByRole("columnheader", { name: /Caller name/ })).toBeInTheDocument();
    await waitFor(() => expect(runs).toHaveLength(1));

    await user.type(screen.getByRole("textbox", { name: "Name for Caller name" }), "Who rang");
    await user.click(screen.getByRole("radio", { name: "Portrait" }));
    await user.click(screen.getByRole("radio", { name: "Letter" }));
    await user.click(screen.getByRole("radio", { name: "2026-11-24" }));
    await user.click(screen.getByRole("radio", { name: "Seconds" }));
    expect(within(preview).getByRole("columnheader", { name: /Who rang/ })).toBeInTheDocument();
    expect(within(preview).getByRole("rowheader", { name: /^2026-11-24 \d\d:05$/ })).toBeInTheDocument();
    expect(within(preview).getByText("65")).toBeInTheDocument();
    expect([...document.querySelectorAll("style")].map((s) => s.textContent).join(" ")).toContain("size: Letter portrait");
    await pause();
    expect(runs).toHaveLength(1);
  });

  it("runs it again when the columns, grouping or order change", async () => {
    const runs = mockReport(calls());
    const { user } = open("/reports/new");
    await waitFor(() => expect(runs).toHaveLength(1));
    await user.click(screen.getByRole("button", { name: "Move Caller name down" }));
    await waitFor(() => expect(runs).toHaveLength(2));
    expect(runs[1]!.body.definition!.columns.map((c) => c.field)).toEqual(["started_at", "disposition", "caller_name", "duration_seconds"]);
    await user.selectOptions(screen.getByRole("combobox", { name: "Group by" }), "day");
    await waitFor(() => expect(runs).toHaveLength(3));
    // Grouped by date, the date format names the groups, so it runs the report too.
    await user.click(screen.getByRole("radio", { name: "2026-11-24" }));
    await waitFor(() => expect(runs).toHaveLength(4));
    expect(runs[3]!.body.definition).toMatchObject({ group_by: "day", date_format: "yyyy-mm-dd" });
  });

  it("saves the names, page and formats it didn't send", async () => {
    mockReport(calls());
    const saved = mockTemplateSave(makeTemplate({ id: 41, report_key: "custom", tenant_id: 7 }));
    const { user } = open("/reports/new");
    await user.type(await screen.findByRole("textbox", { name: "Name for Caller name" }), "Who rang");
    await user.click(screen.getByRole("radio", { name: "Letter" }));
    await user.click(screen.getByRole("radio", { name: "Seconds" }));
    await user.click(screen.getByRole("button", { name: "Save report" }));
    const dialog = await screen.findByRole("dialog", { name: "Save as template" });
    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "Mine");
    await user.click(within(dialog).getByRole("button", { name: "Save template" }));
    expect(await screen.findByText("Template 41")).toBeInTheDocument();
    expect((saved[0] as { definition: CustomDefinition }).definition).toMatchObject({
      paper: "letter", duration_format: "seconds",
      columns: expect.arrayContaining([{ field: "caller_name", label: "Who rang" }]),
    });
  });
});

it("sends the filters chosen on the chips", async () => {
  const runs = mockReport(custom());
  open("/reports/new?range=last_30_days");
  await waitFor(() => expect(runs).toHaveLength(1));
  expect(runs[0]!.body.filters).toEqual({ ...DEFAULT_FILTERS, range: "last_30_days" });
  expect(screen.getByRole("button", { name: "Date: last 30 days" })).toBeInTheDocument();
});

it("shows the server's refusal in the preview, announced", async () => {
  mockReport({ status: 422, detail: HOUR_REFUSAL });
  open("/reports/new");
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent(HOUR_REFUSAL);
  expect(within(screen.getByRole("region", { name: "Preview" })).getByRole("alert")).toBe(alert);
});

it("shows the request validator's refusal as the server sends it (a list about the whole body)", async () => {
  mockReport({ status: 422, detail: [{ type: "value_error", loc: ["body"], msg: `Value error, ${HOUR_REFUSAL}` }] });
  open("/reports/new");
  const preview = screen.getByRole("region", { name: "Preview" });
  expect(await within(preview).findByRole("alert")).toHaveTextContent(HOUR_REFUSAL);
});

it("lists the definition's problems instead of previewing it", async () => {
  const runs = mockReport(custom());
  const { user } = open("/reports/new");
  await waitFor(() => expect(runs).toHaveLength(1));
  await user.type(screen.getByRole("textbox", { name: "Name for Caller name" }), "Who​");
  const preview = screen.getByRole("region", { name: "Preview" });
  expect(await within(preview).findByText("Take the control characters out of the column name.")).toBeInTheDocument();
  await new Promise((resolve) => setTimeout(resolve, 600));
  expect(runs).toHaveLength(1);
});

it("says caller numbers are being prepared", async () => {
  mockReport(custom({ preparing: true }));
  open("/reports/new");
  expect(await screen.findByText("Preparing caller numbers…")).toBeInTheDocument();
});

it("saves a new report as a custom template, newest first, and opens it", async () => {
  mockReport(custom());
  const saved = mockTemplateSave(makeTemplate({ id: 41, report_key: "custom", tenant_id: 7 }));
  const { user } = open("/reports/new");
  await user.selectOptions(await screen.findByRole("combobox", { name: "Group by" }), "department");
  await user.click(screen.getByRole("button", { name: "Save report" }));
  const dialog = await screen.findByRole("dialog", { name: "Save as template" });
  await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "Weekly by department");
  await user.click(within(dialog).getByRole("button", { name: "Save template" }));
  expect(await screen.findByText("Template 41")).toBeInTheDocument();
  expect(saved[0]).toEqual({
    name: "Weekly by department", report_key: "custom", filters: DEFAULT_FILTERS, sort: null, desc: true,
    definition: { ...DEFAULT_DEFINITION, group_by: "department" }, shares: { roles: [], departments: [] },
  });
});

it("shows the server's refusal inline, never as a toast", async () => {
  mockReport(custom());
  mockTemplateSave({ status: 422, detail: "This report is too large to save." });
  const { user } = open("/reports/new");
  await user.click(await screen.findByRole("button", { name: "Save report" }));
  const dialog = await screen.findByRole("dialog", { name: "Save as template" });
  await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "x");
  await user.click(within(dialog).getByRole("button", { name: "Save template" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent("This report is too large to save.");
  expect(document.querySelector("[data-sonner-toast]")).toBeNull();
});

it("says a text search isn't saved with the template", async () => {
  mockReport(custom());
  const { user } = open("/reports/new?caller_name=Ana");
  await user.click(await screen.findByRole("button", { name: "Save report" }));
  expect(await screen.findByText("Caller number lists and caller name, company and reference searches aren't saved with a template."))
    .toBeInTheDocument();
});

it("edits a saved custom report, keeps its definition and filters, and saves it newest first", async () => {
  mockTemplate(makeTemplate({
    id: 7, name: "Daily calls", report_key: "custom", sort: "duration_seconds", desc: false,
    filters: { ...DEFAULT_FILTERS, range: "last_30_days" },
    definition: { ...DEFAULT_DEFINITION, layout: "table", group_by: "day" },
  }));
  const runs = mockReport(custom());
  const patches = mockTemplatePatch(makeTemplate({ id: 7, version: 2, report_key: "custom" }));
  const { user } = open("/reports/t/7/edit");
  expect(await screen.findByRole("heading", { level: 1, name: "Daily calls" })).toBeInTheDocument();
  expect(await screen.findByRole("combobox", { name: "Group by" })).toHaveValue("day");
  await waitFor(() => expect(runs).toHaveLength(1));
  expect(runs[0]!.body.filters).toEqual({ ...DEFAULT_FILTERS, range: "last_30_days" });
  await user.click(screen.getByRole("radio", { name: "Portrait" }));
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText("Template 7")).toBeInTheDocument();
  expect(patches[0]).toEqual({
    version: 1, filters: { ...DEFAULT_FILTERS, range: "last_30_days" }, sort: null, desc: true,
    definition: { ...DEFAULT_DEFINITION, group_by: "day", orientation: "portrait" },
  });
});

it("shows a refused change above Save changes, and stays", async () => {
  mockTemplate(makeTemplate({ id: 7, report_key: "custom", definition: DEFAULT_DEFINITION }));
  mockReport(custom());
  mockTemplatePatch({ status: 422, detail: "None of this report's columns are open to you." });
  const { user } = open("/reports/t/7/edit");
  await user.click(await screen.findByRole("button", { name: "Save changes" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("None of this report's columns are open to you.");
  expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
  expect(document.querySelector("[data-sonner-toast]")).toBeNull();
});

it("doesn't edit a template the person can't change, or a ready-made one", async () => {
  mockReport(custom());
  mockTemplate(makeTemplate({ id: 7, report_key: "custom", can_manage: false, definition: DEFAULT_DEFINITION }));
  const first = open("/reports/t/7/edit");
  expect(await screen.findByText("You can't change this template")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  first.unmount();

  mockTemplate(makeTemplate({ id: 8, report_key: "call_detail" }));
  open("/reports/t/8/edit");
  expect(await screen.findByText("Only a custom report can be edited here")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back to the template" })).toHaveAttribute("href", "/reports/t/8");
});

it("cancels back to where it came from", async () => {
  mockReport(custom());
  mockTemplate(makeTemplate({ id: 7, report_key: "custom", definition: DEFAULT_DEFINITION }));
  open("/reports/t/7/edit");
  expect(await screen.findByRole("link", { name: "Cancel" })).toHaveAttribute("href", "/reports/t/7");
});

it("is closed to someone without reports.build", async () => {
  mockShell();
  const runs = mockReport(custom());
  renderRoutes(appRoutes, { me: withCaps(manager, { remove: ["reports.build"] }), path: "/reports/new" });
  expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  expect(runs).toEqual([]);
});

it("is reached through the app's lazy routes for a manager", async () => {
  mockShell();
  mockReport(custom());
  renderRoutes(appRoutes, { me: manager, path: "/reports/new" });
  expect(await screen.findByRole("heading", { level: 1, name: "New report" })).toBeInTheDocument();
});

describe("saving an edit", () => {
  const CONFLICT = "Someone changed this template meanwhile. Reload it to see their changes.";

  it("sends the version the edit started from, and offers Reload after a conflict", async () => {
    mockTemplate(makeTemplate({ id: 7, version: 1, report_key: "custom", definition: DEFAULT_DEFINITION }));
    mockReport(custom());
    const patches = mockTemplatePatch({ status: 409, detail: CONFLICT });
    const { user, queryClient } = open("/reports/t/7/edit");
    await screen.findByRole("combobox", { name: "Group by" });
    // Someone else saves; the page refetches (as on window focus) and gets the newer version.
    mockTemplate(makeTemplate({ id: 7, version: 2, report_key: "custom", definition: { ...DEFAULT_DEFINITION, group_by: "month" } }));
    await queryClient.invalidateQueries({ queryKey: templateKeys.all });
    await waitFor(() => expect(queryClient.getQueryData<ReportTemplate>(templateKeys.one(7, null))?.version).toBe(2));
    expect(screen.getByRole("combobox", { name: "Group by" })).toHaveValue("none"); // still the edit in hand
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(CONFLICT);
    expect((patches[0] as { version: number }).version).toBe(1);

    await user.click(screen.getByRole("button", { name: "Reload" }));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Group by" })).toHaveValue("month"));
    expect(screen.queryByRole("alert")).toBeNull();
    const saved = mockTemplatePatch(makeTemplate({ id: 7, version: 3, report_key: "custom" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Template 7")).toBeInTheDocument();
    expect((saved[0] as { version: number }).version).toBe(2);
  });

  it("forgets the template's cached runs, so its page never shows the old columns", async () => {
    mockTemplate(makeTemplate({ id: 7, report_key: "custom", definition: DEFAULT_DEFINITION }));
    mockReport(custom());
    mockTemplatePatch(makeTemplate({ id: 7, version: 2, report_key: "custom" }));
    const { user, queryClient } = open("/reports/t/7/edit");
    queryClient.setQueryData(templateKeys.run(7, { page: 1, page_size: 50, sort: null, desc: true }), custom());
    queryClient.setQueryData(templateKeys.run(8, { page: 1, page_size: 50, sort: null, desc: true }), custom());
    await user.click(await screen.findByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Template 7")).toBeInTheDocument();
    expect(queryClient.getQueryCache().findAll({ queryKey: [...templateKeys.all, "run", 7] })).toEqual([]);
    expect(queryClient.getQueryCache().findAll({ queryKey: [...templateKeys.all, "run", 8] })).toHaveLength(1);
  });

  it("clears a refusal once the report changes", async () => {
    mockTemplate(makeTemplate({ id: 7, report_key: "custom", definition: DEFAULT_DEFINITION }));
    mockReport(custom());
    mockTemplatePatch({ status: 422, detail: "None of this report's columns are open to you." });
    const { user } = open("/reports/t/7/edit");
    await user.click(await screen.findByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("None of this report's columns are open to you.");
    await user.click(screen.getByRole("radio", { name: "Portrait" }));
    expect(screen.queryByText("None of this report's columns are open to you.")).toBeNull();
  });

  it("puts a saved sort by a column that isn't chosen back to newest first", async () => {
    mockTemplate(makeTemplate({ id: 7, report_key: "custom", definition: { ...DEFAULT_DEFINITION, sort: "caller_id", desc: false } }));
    const runs = mockReport(custom());
    const patches = mockTemplatePatch(makeTemplate({ id: 7, version: 2, report_key: "custom" }));
    const { user } = open("/reports/t/7/edit");
    await waitFor(() => expect(runs).toHaveLength(1));
    expect(runs[0]!.body.definition).toMatchObject({ sort: null, desc: true });
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(patches).toHaveLength(1));
    expect((patches[0] as { definition: CustomDefinition }).definition).toMatchObject({ sort: null, desc: true });
  });
});
