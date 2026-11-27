import { createElement } from "react";
import { http, HttpResponse } from "msw";
import { vi } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import { TemplatePage } from "./TemplatePage";
import { DEFAULT_FILTERS } from "./useReportFilters";
import type { ReportTemplate, TemplateList, TemplateSummary } from "./templates";
import { OUTCOME_LABELS, REPORT_KEYS, REPORT_TITLES, type Column, type ColumnKind, type ExportJob, type ExportRequest, type FieldInfo, type ReportCatalog,
  type ReportOutcome, type ReportRequest, type ReportResult, type Table } from "./types";

const DESCRIPTIONS = {
  department_summary: "Calls and outcomes by department, with peak hours.",
  messages_and_missed: "Messages taken and calls that hung up, and whether each was returned.",
  put_through: "Calls put through, by person and by department, and the tries nobody answered.",
  call_detail: "Every call, one row each.",
  period_summary: "Calls by day, week or month, with the change on the period before.",
  peak_hours: "Calls by weekday and hour, on the organisation's clock.",
  top_callers: "Callers who rang more than once, most calls first.",
  caller_history: "Every call from one number.",
  spam_and_blocked: "Blocked calls and likely spam, and why.",
  staff_dial_out: "Outside calls staff made through Keeva, by person.",
};
export const col = (key: string, label: string, kind: ColumnKind, sortable = false): Column => ({ key, label, kind, sortable });

const field = (key: string, label: string, kind: ColumnKind, more: Partial<FieldInfo> = {}): FieldInfo =>
  ({ key, label, kind, sortable: true, aggregate: null, encrypted: false, ...more });
const SUM = { aggregate: "sum" } as const;
const COUNT = { aggregate: "count_true" } as const;
const SUMMARY = { sortable: false, encrypted: true } as const;

/** The custom report's 22 fields, as the server's FIELDS lists them (backend/services/reports/fields.py). */
export const makeFields = (): FieldInfo[] => [
  field("started_at", "Date and time", "datetime"),
  field("caller_id", "Caller number", "text"),
  field("caller_name", "Caller name", "text"),
  field("caller_company", "Company", "text"),
  field("reference_number", "Reference", "text"),
  field("intent_detected", "Reason for calling", "text"),
  field("disposition", "Outcome", "text"),
  field("duration_seconds", "Length", "duration", SUM),
  field("department", "Department", "text"),
  field("put_through_to", "Put through to", "text"),
  field("transferred_to_extension", "Extension", "text"),
  field("transfer_warm", "Warm", "bool", COUNT),
  field("transfer_wait_seconds", "Wait", "duration", SUM),
  field("after_hours", "After hours", "bool", COUNT),
  field("callback_number", "Callback number", "text"),
  field("returned_at", "Returned", "datetime"),
  field("is_test", "Test call", "bool", COUNT),
  field("flagged", "Asked for instructions", "bool", COUNT),
  field("needs_attention", "Needs attention", "bool", COUNT),
  field("spam", "Likely spam", "bool", COUNT),
  field("ai_summary", "Summary", "text", SUMMARY),
  field("action_items", "Action items", "text", SUMMARY),
];

/** The fields offered to someone without calls.view: no summaries or action items (20). */
export const FIELDS_WITHOUT_SUMMARIES: FieldInfo[] = makeFields().filter((f) => !f.encrypted);

export function makeCatalog(overrides: Partial<ReportCatalog> = {}): ReportCatalog {
  return {
    reports: REPORT_KEYS.map((key) => ({ key, title: REPORT_TITLES[key], description: DESCRIPTIONS[key] })),
    departments: [{ key: "sales", label: "Sales" }, { key: "support", label: "Support" }, { key: "none", label: "No department" }],
    people: ["Ana Kaya", "Bo Lee"],
    can_export: true,
    fields: makeFields(),
    ...overrides,
  };
}

const dept = (department: string, total: number, completed: number, transferred: number, put_through_rate: number,
  voicemail: number, not_returned: number, abandoned: number, average_seconds: number | null, average_wait: number | null,
  repeat_callers: number) =>
  ({ department, total, completed, transferred, put_through_rate, voicemail, not_returned, abandoned, blocked: 0,
     average_seconds, average_wait, repeat_callers });

export const DEPARTMENT_TABLE: Table = {
  key: "departments", title: "By department",
  columns: [col("department", "Department", "text"), col("total", "Calls", "int"), col("completed", "Answered by Keeva", "int"),
    col("transferred", "Put through", "int"), col("put_through_rate", "Put-through rate", "percent"), col("voicemail", "Messages", "int"),
    col("not_returned", "Not returned", "int"), col("abandoned", "Abandoned", "int"), col("blocked", "Blocked", "int"),
    col("average_seconds", "Average length", "duration"), col("average_wait", "Average wait", "duration"), col("repeat_callers", "Repeat callers", "int")],
  rows: [dept("Sales", 54, 20, 25, 0.463, 5, 2, 4, 192, 21, 4), dept("Support", 60, 30, 15, 0.25, 8, 3, 7, 65, 14, 5),
    dept("No department", 6, 4, 0, 0, 1, 0, 1, null, null, 0)],
  total: dept("Total", 120, 54, 40, 0.333, 14, 5, 12, 130, 18, 9),
  total_rows: 3, page: 1, page_size: 3, groups: [],
};

const SERIES: ReportOutcome[] = ["completed", "transferred", "voicemail", "abandoned", "blocked"];
export function makeReportResult(overrides: Partial<ReportResult> = {}): ReportResult {
  return {
    key: "department_summary", title: "Department summary", subtitle: "Calls and outcomes by department",
    organisation: "Acme Corp", generated_by: "Mo Manager", generated_at: "2026-11-24T10:05:00", time_zone: "Asia/Dubai",
    period_label: "18–24 Nov 2026",
    chips: ["Date: last 7 days", "Departments: all (2)", "Person: any", "Excludes test calls"],
    cards: [
      { key: "total", label: "Total calls", value: 120, display: "120", note: "↑ 20% on the 7 days before by this time", tone: "neutral" },
      { key: "answered", label: "Answered by Keeva", value: 54, display: "54", note: "45% of calls", tone: "neutral" },
      { key: "put_through", label: "Put through", value: 40, display: "40", note: "33% of calls · 75% warm", tone: "neutral" },
      { key: "messages", label: "Messages taken", value: 14, display: "14", note: "5 not returned", tone: "neutral" },
      { key: "abandoned", label: "Abandoned", value: 12, display: "12", note: "10% of calls · ↑ 4 calls on the 7 days before by this time", tone: "bad" },
      { key: "wait", label: "Average wait during transfer", value: 18, display: "0:18", note: "Longest 1:05", tone: "neutral" },
    ],
    bars: { title: "Outcomes by department", series: SERIES.map((key) => ({ key, label: OUTCOME_LABELS[key] })),
      rows: [{ label: "Sales", values: [20, 25, 5, 4, 0], total: 54 }, { label: "Support", values: [30, 15, 8, 7, 0], total: 60 },
        { label: "No department", values: [4, 0, 1, 1, 0], total: 6 }] },
    heatmap: { title: "Peak hours", rows: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], columns: ["09:00", "10:00", "11:00"],
      values: [[4, 10, 2], [1, 0, 3], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0]] },
    tables: [DEPARTMENT_TABLE],
    truncated: false,
    preparing: false,
    line: null,
    page: { orientation: "landscape", paper: "a4" },
    formats: null,
    download_limit: null,
    ...overrides,
  };
}

type Failure = { status: number; detail?: unknown };
const fail = (f: Failure) => HttpResponse.json({ detail: f.detail ?? "Something went wrong." }, { status: f.status });

/** GET /api/reports. Returns each request's query. */
export function mockCatalog(catalog: ReportCatalog | Failure = makeCatalog()) {
  const asked: URLSearchParams[] = [];
  server.use(http.get("/api/reports", ({ request }) => {
    asked.push(new URL(request.url).searchParams);
    return "status" in catalog ? fail(catalog) : HttpResponse.json(catalog);
  }));
  return asked;
}

/** POST /api/reports/:key. Returns each call's key, query and body. */
export function mockReport(result: ReportResult | Failure = makeReportResult()) {
  const calls: { key: string; query: URLSearchParams; body: ReportRequest }[] = [];
  server.use(http.post("/api/reports/:key", async ({ request, params }) => {
    calls.push({ key: String(params.key), query: new URL(request.url).searchParams, body: (await request.json()) as ReportRequest });
    return "status" in result ? fail(result) : HttpResponse.json(result);
  }));
  return calls;
}

/** A background download as the server lists it. */
export const makeExportJob = (overrides: Partial<ExportJob> = {}): ExportJob => ({
  id: "j".repeat(22), report: "call_detail", title: "Call detail", format: "xlsx", status: "preparing", rows: 6000,
  truncated: false, created_at: "2026-11-26T10:05:00", expires_at: null, error: null, ...overrides,
});

/** POST /api/reports/:key/export: "a,b" as a file, named when fileName is given; `preparing` answers 202 with that job instead. */
export function mockExport({ fileName, status, detail, preparing }: { fileName?: string; status?: number; detail?: string; preparing?: ExportJob } = {}) {
  const calls: { key: string; query: URLSearchParams; body: ExportRequest }[] = [];
  server.use(http.post("/api/reports/:key/export", async ({ request, params }) => {
    calls.push({ key: String(params.key), query: new URL(request.url).searchParams, body: (await request.json()) as ExportRequest });
    if (status) return fail({ status, detail });
    if (preparing) return HttpResponse.json(preparing, { status: 202 });
    const headers: Record<string, string> = { "Content-Type": "application/octet-stream" };
    if (fileName) headers["Content-Disposition"] = `attachment; filename="${fileName}"`;
    return new HttpResponse("a,b\n", { headers });
  }));
  return calls;
}

/** GET /api/reports/exports: the person's background downloads. Returns each request's query, as mockCatalog does. */
export function mockDownloads(jobs: ExportJob[] | Failure = []) {
  const asked: URLSearchParams[] = [];
  server.use(http.get("/api/reports/exports", ({ request }) => {
    asked.push(new URL(request.url).searchParams);
    return "status" in jobs ? fail(jobs) : HttpResponse.json(jobs);
  }));
  return asked;
}

/** jsdom can't save files: records each saved name instead. */
export function stubSaving(): string[] {
  const saved: string[] = [];
  URL.createObjectURL = vi.fn(() => "blob:report");
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download); });
  return saved;
}

/** The app shell's own request (as KnowledgePage.test.tsx:744 does). */
export const mockShell = () => server.use(http.get("/api/live-calls", () => HttpResponse.json([])));

export const makeTemplateSummary = (overrides: Partial<TemplateSummary> = {}): TemplateSummary => ({
  id: 12, name: "Weekly sales", report_key: "call_detail", report_title: "Call detail", owner_name: "Mo Manager",
  is_owner: true, can_manage: true, shared_with: [], tenant_id: 7, updated_at: "2026-11-24T10:05:00", ...overrides,
});

export const makeTemplate = (overrides: Partial<ReportTemplate> = {}): ReportTemplate => ({
  ...makeTemplateSummary(), version: 1, filters: DEFAULT_FILTERS, sort: null, desc: true, problem: null,
  shares: { roles: [], departments: [] }, ...overrides,
});

/** GET /api/reports/templates. Returns each request's query. */
export function mockTemplateList(list: TemplateList | Failure) {
  const asked: URLSearchParams[] = [];
  server.use(http.get("/api/reports/templates", ({ request }) => {
    asked.push(new URL(request.url).searchParams);
    return "status" in list ? fail(list) : HttpResponse.json(list);
  }));
  return asked;
}

/** GET /api/reports/templates/:id. Returns each request's query. */
export function mockTemplate(template: ReportTemplate | Failure = makeTemplate()) {
  const asked: URLSearchParams[] = [];
  server.use(http.get("/api/reports/templates/:id", ({ request }) => {
    asked.push(new URL(request.url).searchParams);
    return "status" in template ? fail(template) : HttpResponse.json(template);
  }));
  return asked;
}

/** POST /api/reports/templates/:id/run. Returns the parsed bodies. */
export function mockTemplateRun(result: ReportResult | Failure = makeReportResult()) {
  const runs: unknown[] = [];
  server.use(http.post("/api/reports/templates/:id/run", async ({ request }) => {
    runs.push(await request.json());
    return "status" in result ? fail(result) : HttpResponse.json(result);
  }));
  return runs;
}

export const filtersWith = (partial: Partial<typeof DEFAULT_FILTERS>) => ({ ...DEFAULT_FILTERS, ...partial });

/** PATCH /api/reports/templates/:id. Returns the parsed bodies; a Failure answers with its status and detail. */
export function mockTemplatePatch(result: ReportTemplate | Failure = makeTemplate()) {
  const patches: unknown[] = [];
  server.use(http.patch("/api/reports/templates/:id", async ({ request }) => {
    patches.push(await request.json());
    return "status" in result ? fail(result) : HttpResponse.json(result);
  }));
  return patches;
}

/** POST /api/reports/templates/:id/export: "a,b\n". Returns the parsed bodies. */
export function mockTemplateExport() {
  const asked: unknown[] = [];
  server.use(http.post("/api/reports/templates/:id/export", async ({ request }) => {
    asked.push(await request.json());
    return new HttpResponse("a,b\n", { headers: { "Content-Type": "application/octet-stream" } });
  }));
  return asked;
}

/** DELETE /api/reports/templates/:id. Returns the deleted ids. */
export function mockTemplateDelete() {
  const deleted: string[] = [];
  server.use(http.delete("/api/reports/templates/:id", ({ params }) => {
    deleted.push(String(params.id));
    return new HttpResponse(null, { status: 204 });
  }));
  return deleted;
}

/** POST /api/reports/templates. Returns the parsed bodies; delayMs holds the answer back. */
export function mockTemplateSave(result: ReportTemplate | Failure = makeTemplate(), { delayMs = 0 }: { delayMs?: number } = {}) {
  const saved: unknown[] = [];
  server.use(http.post("/api/reports/templates", async ({ request }) => {
    saved.push(await request.json());
    if (delayMs) await new Promise((resolve) => setTimeout(resolve, delayMs));
    return "status" in result ? fail(result) : HttpResponse.json(result, { status: 201 });
  }));
  return saved;
}

/** POST /api/reports/templates/:id/clone. Returns the parsed bodies. */
export function mockTemplateClone(result: ReportTemplate | Failure = makeTemplate()) {
  const cloned: unknown[] = [];
  server.use(http.post("/api/reports/templates/:id/clone", async ({ request }) => {
    cloned.push(await request.json());
    return "status" in result ? fail(result) : HttpResponse.json(result, { status: 201 });
  }));
  return cloned;
}

/** PUT /api/reports/templates/:id/shares. Returns the parsed bodies. */
export function mockTemplateShare(result: ReportTemplate | Failure = makeTemplate()) {
  const shared: unknown[] = [];
  server.use(http.put("/api/reports/templates/:id/shares", async ({ request }) => {
    shared.push(await request.json());
    return "status" in result ? fail(result) : HttpResponse.json(result);
  }));
  return shared;
}

/** Renders the template page at /reports/t/:id, with /reports to land on. */
export const open = (who: Me = makeMe("manager"), path = "/reports/t/12") =>
  renderRoutes([{ path: "/reports/t/:id", element: createElement(TemplatePage) }, { path: "/reports", element: createElement("p", null, "Reports list") }],
    { path, me: who });
