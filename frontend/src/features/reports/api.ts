// The reports API: the catalogue, a report run and a download (backend/routers/reports.py).
import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, request, type Query } from "@/lib/api";
import type { ExportRequest, ReportCatalog, ReportFilters, ReportKey, ReportRequest, ReportResult } from "./types";

/** A report over a year of calls takes longer than an ordinary request. */
export const REPORT_TIMEOUT_MS = 30_000;
/** A PDF or spreadsheet of every call takes longer still. */
export const EXPORT_TIMEOUT_MS = 120_000;

export const reportKeys = {
  all: ["reports"] as const,
  catalog: (tenantId: number | null) => ["reports", "catalog", tenantId] as const,
  run: (key: ReportKey, req: ReportRequest) => ["reports", "run", key, req] as const,
  // Background downloads (GET /api/reports/exports): every organisation's list, and one organisation's
  exportsAll: ["reports", "exports"] as const,
  exports: (tenantId: number | null) => ["reports", "exports", tenantId] as const,
};

/** The server takes the organisation from the query. Unnamed, the request names the tab's own (withOrganisation). */
const tenantQuery = (filters: Pick<ReportFilters, "tenant_id">): Query | undefined =>
  filters.tenant_id === null ? undefined : { tenant_id: filters.tenant_id };

export const catalogQuery = (tenantId: number | null) =>
  queryOptions({
    queryKey: reportKeys.catalog(tenantId),
    queryFn: ({ signal }) => api.get<ReportCatalog>("/api/reports", tenantQuery({ tenant_id: tenantId }), signal),
    staleTime: 5 * 60_000, // the reports, departments and people change rarely
  });

export const runReport = (key: ReportKey, req: ReportRequest, signal?: AbortSignal) =>
  request<ReportResult>(`/api/reports/${key}`, {
    method: "POST",
    body: req,
    query: tenantQuery(req.filters),
    signal,
    timeoutMs: REPORT_TIMEOUT_MS,
  });

export const reportQuery = (key: ReportKey, req: ReportRequest) =>
  queryOptions({
    queryKey: reportKeys.run(key, req),
    queryFn: ({ signal }) => runReport(key, req, signal),
    placeholderData: keepPreviousData,
  });

function saveBlob(blob: Blob, fileName: string) {
  const href = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = href;
  link.download = fileName;
  link.click();
  URL.revokeObjectURL(href);
}

/** Downloads the report and saves it under the server's name (or the report's key). Returns the saved name. */
export async function downloadReport(key: ReportKey, req: ExportRequest): Promise<string> {
  const { blob, fileName } = await api.postForFile(`/api/reports/${key}/export`, req, {
    query: tenantQuery(req.filters),
    timeoutMs: EXPORT_TIMEOUT_MS,
  });
  const name = fileName ?? `${key.replaceAll("_", "-")}.${req.format}`;
  saveBlob(blob, name);
  return name;
}
