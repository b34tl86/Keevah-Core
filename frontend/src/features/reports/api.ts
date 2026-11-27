// The reports API: the catalogue, a report run and a download (backend/routers/reports.py).
import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, request, type FileResult, type Query } from "@/lib/api";
import type { ExportJob, ExportRequest, ReportCatalog, ReportFilters, ReportKey, ReportRequest, ReportResult } from "./types";

/** A report over a year of calls takes longer than an ordinary request. */
export const REPORT_TIMEOUT_MS = 30_000;
/** A PDF or spreadsheet of every call takes longer still. */
export const EXPORT_TIMEOUT_MS = 120_000;

export const reportKeys = {
  all: ["reports"] as const,
  catalog: (tenantId: number | null) => ["reports", "catalog", tenantId] as const,
  run: (key: ReportKey | "custom", req: ReportRequest) => ["reports", "run", key, req] as const,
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

export const runReport = (key: ReportKey | "custom", req: ReportRequest, signal?: AbortSignal) =>
  request<ReportResult>(`/api/reports/${key}`, {
    method: "POST",
    body: req,
    query: tenantQuery(req.filters),
    signal,
    timeoutMs: REPORT_TIMEOUT_MS,
  });

/** While the server is still preparing caller numbers (result.preparing), a report asks again every 15 seconds. */
export const PREPARING_REFETCH_MS = 15_000;
export const refetchWhilePreparing = (query: { state: { data?: ReportResult } }): number | false =>
  query.state.data?.preparing ? PREPARING_REFETCH_MS : false;

export const reportQuery = (key: ReportKey | "custom", req: ReportRequest) =>
  queryOptions({
    queryKey: reportKeys.run(key, req),
    queryFn: ({ signal }) => runReport(key, req, signal),
    placeholderData: keepPreviousData,
    refetchInterval: refetchWhilePreparing,
  });

export function saveBlob(blob: Blob, fileName: string) {
  const href = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = href;
  link.download = fileName;
  link.click();
  URL.revokeObjectURL(href);
}

/** What a download came to: a file saved now, or a job the server will prepare (a large download, answered 202). */
export type DownloadOutcome = { kind: "saved"; name: string } | { kind: "preparing"; job: ExportJob };

/** Saves a file answer under the server's name (or `fallback`); a 202 is a job, and nothing is saved. */
export async function saveOrJob(result: FileResult, fallback: string): Promise<DownloadOutcome> {
  if (result.status === 202) return { kind: "preparing", job: JSON.parse(await result.blob.text()) as ExportJob };
  const name = result.fileName ?? fallback;
  saveBlob(result.blob, name);
  return { kind: "saved", name };
}

/** Downloads the report: saved under the server's name (or the report's key), or handed to the background. */
export async function downloadReport(key: ReportKey | "custom", req: ExportRequest): Promise<DownloadOutcome> {
  const result = await api.postForFile(`/api/reports/${key}/export`, req, {
    query: tenantQuery(req.filters),
    timeoutMs: EXPORT_TIMEOUT_MS,
  });
  return saveOrJob(result, `${key.replaceAll("_", "-")}.${req.format}`);
}

/** Saves a prepared download under the server's name. Returns the saved name. */
export async function downloadExport(job: ExportJob): Promise<string> {
  const { blob, fileName } = await api.getFile(`/api/reports/exports/${job.id}/download`, { timeoutMs: EXPORT_TIMEOUT_MS });
  const name = fileName ?? `${job.report.replaceAll("_", "-")}.${job.format}`;
  saveBlob(blob, name);
  return name;
}

/** The wait before asking again about a download in progress: 2 seconds, doubling, never more than 30. */
export const nextPollMs = (polls: number) => Math.min(30_000, 2_000 * 2 ** polls);

/**
 * The person's own downloads (newest 20). While one is preparing it asks again after nextPollMs, backing off; with
 * none preparing it stops, and a hidden tab never polls (it catches up when the tab is shown again). `since` holds
 * the update count at which the list was first seen preparing, so the back-off starts over for the next download;
 * the caller keeps it (a ref), so it isn't shared between pages or kept anywhere.
 */
export const downloadsQuery = (tenantId: number | null, since: { current: number | null } = { current: null }) =>
  queryOptions({
    queryKey: reportKeys.exports(tenantId),
    queryFn: ({ signal }) => api.get<ExportJob[]>("/api/reports/exports", undefined, signal),
    refetchInterval: (query) => {
      if (!query.state.data?.some((job) => job.status === "preparing")) {
        since.current = null;
        return false;
      }
      // A failed ask counts too, so an outage or a 429 backs off further instead of hammering the server.
      const asks = query.state.dataUpdateCount + query.state.errorUpdateCount;
      since.current ??= asks;
      return nextPollMs(Math.max(0, asks - since.current));
    },
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  });
