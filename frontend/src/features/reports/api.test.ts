import { DEFAULT_FILTERS } from "./useReportFilters";
import { downloadReport, runReport } from "./api";
import { mockExport, mockReport, stubSaving } from "./test-utils";

it("runReport posts the request and names a super admin's chosen organisation in the query", async () => {
  const calls = mockReport();
  await runReport("department_summary", { filters: { ...DEFAULT_FILTERS, tenant_id: 8 }, page: 1, page_size: 50, sort: null, desc: true });
  expect(calls[0]!.query.get("tenant_id")).toBe("8");
  expect(calls[0]!.body.filters.tenant_id).toBe(8);
});
it("downloadReport saves the file under the server's name, or the report's key", async () => {
  const saved = stubSaving();
  mockExport({ fileName: "department-summary-20261124-100500.pdf" });
  expect(await downloadReport("department_summary", { filters: DEFAULT_FILTERS, format: "pdf", sort: null, desc: true })).toBe("department-summary-20261124-100500.pdf");
  mockExport();
  expect(await downloadReport("call_detail", { filters: DEFAULT_FILTERS, format: "csv", sort: "caller_id", desc: false })).toBe("call-detail.csv");
  expect(saved).toEqual(["department-summary-20261124-100500.pdf", "call-detail.csv"]);
});
