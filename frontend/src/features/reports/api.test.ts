import { DEFAULT_FILTERS } from "./useReportFilters";
import { downloadReport, runReport } from "./api";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { downloadExport } from "./api";
import { downloadTemplate } from "./templates";
import { makeExportJob, mockExport, mockReport, stubSaving } from "./test-utils";

it("runReport posts the request and names a super admin's chosen organisation in the query", async () => {
  const calls = mockReport();
  await runReport("department_summary", { filters: { ...DEFAULT_FILTERS, tenant_id: 8 }, page: 1, page_size: 50, sort: null, desc: true });
  expect(calls[0]!.query.get("tenant_id")).toBe("8");
  expect(calls[0]!.body.filters.tenant_id).toBe(8);
});
it("downloadReport saves the file under the server's name, or the report's key", async () => {
  const saved = stubSaving();
  mockExport({ fileName: "department-summary-20261124-100500.pdf" });
  expect(await downloadReport("department_summary", { filters: DEFAULT_FILTERS, format: "pdf", sort: null, desc: true })).toEqual({ kind: "saved", name: "department-summary-20261124-100500.pdf" });
  mockExport();
  expect(await downloadReport("call_detail", { filters: DEFAULT_FILTERS, format: "csv", sort: "caller_id", desc: false })).toEqual({ kind: "saved", name: "call-detail.csv" });
  expect(saved).toEqual(["department-summary-20261124-100500.pdf", "call-detail.csv"]);
});
it("downloadReport hands a large download to the background and saves nothing", async () => {
  const saved = stubSaving();
  mockExport({ preparing: makeExportJob({ id: "a".repeat(22), status: "preparing" }) });
  expect(await downloadReport("call_detail", { filters: DEFAULT_FILTERS, format: "xlsx", sort: null, desc: true }))
    .toEqual({ kind: "preparing", job: expect.objectContaining({ id: "a".repeat(22), status: "preparing" }) });
  expect(saved).toEqual([]);
});
it("downloadTemplate hands a large download to the background too, and saves nothing", async () => {
  const saved = stubSaving();
  server.use(http.post("/api/reports/templates/:id/export", () => HttpResponse.json(makeExportJob(), { status: 202 })));
  expect(await downloadTemplate(12, { format: "csv", sort: null, desc: true }, 7)).toEqual({ kind: "preparing", job: expect.objectContaining({ status: "preparing" }) });
  expect(saved).toEqual([]);
});
it("downloadExport saves a prepared file under the server's name", async () => {
  const saved = stubSaving();
  server.use(http.get("/api/reports/exports/:id/download", () =>
    new HttpResponse("a,b\n", { headers: { "Content-Disposition": 'attachment; filename="call-detail-20261124.xlsx"' } })));
  expect(await downloadExport(makeExportJob({ id: "b".repeat(22), status: "ready" }))).toBe("call-detail-20261124.xlsx");
  expect(saved).toEqual(["call-detail-20261124.xlsx"]);
});
