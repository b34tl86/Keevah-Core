// Saved report templates API and shapes, mirroring backend/schemas/report_templates.py (router: /api/reports/templates).
import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, request, type Query } from "@/lib/api";
import { EXPORT_TIMEOUT_MS, refetchWhilePreparing, REPORT_TIMEOUT_MS, saveOrJob, type DownloadOutcome } from "./api";
import type { CustomDefinition, ExportFormat, ReportFilters, ReportKey, ReportResult } from "./types";

export interface ShareOption {
  id: number;
  name: string;
}

export interface ShareOptions {
  roles: ShareOption[];
  departments: { key: string; label: string }[];
}

export interface Shares {
  roles: number[];
  departments: string[];
}

export interface TemplateSummary {
  id: number;
  name: string;
  report_key: ReportKey | "custom";
  report_title: string;
  /** "A colleague" when the owner has no full name; the server decides. */
  owner_name: string;
  is_owner: boolean;
  can_manage: boolean;
  /** Role names and department labels; [] is private. */
  shared_with: string[];
  tenant_id: number | null;
  updated_at: string;
}

export interface ReportTemplate extends TemplateSummary {
  version: number;
  filters: ReportFilters | null;
  sort: string | null;
  desc: boolean;
  problem: string | null;
  shares: Shares | null;
  /** Shared with roles or departments this person can't choose; the server keeps those whatever is sent. */
  has_other_shares?: boolean;
  /** A custom report's columns and layout; null (or absent) for a ready-made report. */
  definition?: CustomDefinition | null;
}

export interface TemplateList {
  mine: TemplateSummary[];
  shared: TemplateSummary[];
  share_options: ShareOptions | null;
  can_build: boolean;
}

export interface TemplateRunRequest {
  filters?: ReportFilters | null;
  /** Another period, open to anyone who can open the template; nothing else changes. */
  dates?: Pick<ReportFilters, "range" | "date_from" | "date_to">;
  page: number;
  page_size: number;
  sort: string | null;
  desc: boolean;
}

export interface TemplateCreate {
  name: string;
  report_key: ReportKey | "custom";
  filters: ReportFilters;
  sort: string | null;
  desc: boolean;
  shares: Shares;
  /** Exactly when report_key is "custom". */
  definition?: CustomDefinition;
}

export interface TemplateChange {
  version: number;
  name?: string;
  filters?: ReportFilters;
  sort?: string | null;
  desc?: boolean;
  /** Only for a custom template. */
  definition?: CustomDefinition;
}

const BASE = "/api/reports/templates";

/** Ruling 1: the server never saves these (templates.NOT_SAVED), so a template would run without them. */
export const unsavedSearches = (f: ReportFilters) =>
  ((f.number_list as string[] | undefined) ?? []).length > 0 || !!f.caller_name || !!f.caller_company || !!f.caller_reference;

/** The server's problem for a custom template naming a field it no longer offers (templates.STALE_DEFINITION). */
export const STALE_DEFINITION = "This report uses a column that's no longer offered. Edit it to choose another.";

/** Where the builder edits a custom template; an operator's link names the organisation, as templateHref does. */
export const templateEditHref = (id: number, tenantId: number | null) =>
  `/reports/t/${id}/edit${tenantId !== null ? `?tenant_id=${tenantId}` : ""}`;

export const templateKeys = {
  all: ["reports", "templates"] as const,
  list: (tenantId: number | null) => ["reports", "templates", "list", tenantId] as const,
  one: (id: number, tenantId: number | null) => ["reports", "templates", "one", id, tenantId] as const,
  run: (id: number, req: TemplateRunRequest) => ["reports", "templates", "run", id, req] as const,
};

/** Unnamed, the request names the tab's own organisation (withOrganisation). */
const tenantQuery = (tenantId: number | null): Query | undefined => (tenantId === null ? undefined : { tenant_id: tenantId });

export const templatesQuery = (tenantId: number | null) =>
  queryOptions({
    queryKey: templateKeys.list(tenantId),
    queryFn: ({ signal }) => api.get<TemplateList>(BASE, tenantQuery(tenantId), signal),
  });

export const templateQuery = (id: number, tenantId: number | null) =>
  queryOptions({
    queryKey: templateKeys.one(id, tenantId),
    queryFn: ({ signal }) => api.get<ReportTemplate>(`${BASE}/${id}`, tenantQuery(tenantId), signal),
  });

export const runTemplate = (id: number, req: TemplateRunRequest, tenantId: number | null, signal?: AbortSignal) =>
  request<ReportResult>(`${BASE}/${id}/run`, {
    method: "POST",
    body: req,
    query: tenantQuery(tenantId),
    signal,
    timeoutMs: REPORT_TIMEOUT_MS,
  });

export const saveTemplate = (body: TemplateCreate, tenantId: number | null) =>
  api.post<ReportTemplate>(BASE, body, tenantQuery(tenantId));

export const changeTemplate = (id: number, body: TemplateChange, tenantId: number | null) =>
  api.patch<ReportTemplate>(`${BASE}/${id}`, body, tenantQuery(tenantId));

export const shareTemplate = (id: number, shares: Shares, tenantId: number | null) =>
  api.put<ReportTemplate>(`${BASE}/${id}/shares`, shares, tenantQuery(tenantId));

export const cloneTemplate = (id: number, name: string, tenantId: number | null) =>
  api.post<ReportTemplate>(`${BASE}/${id}/clone`, { name }, tenantQuery(tenantId));

export const deleteTemplate = (id: number, tenantId: number | null) => api.delete(`${BASE}/${id}`, tenantQuery(tenantId));

/** Downloads the template's report: saved under the server's name, or handed to the background when it is large. */
export async function downloadTemplate(
  id: number,
  req: { format: ExportFormat; sort: string | null; desc: boolean },
  tenantId: number | null,
): Promise<DownloadOutcome> {
  const result = await api.postForFile(`${BASE}/${id}/export`, req, {
    query: tenantQuery(tenantId),
    timeoutMs: EXPORT_TIMEOUT_MS,
  });
  return saveOrJob(result, `template-${id}.${req.format}`);
}

export const templateRunQuery = (id: number, req: TemplateRunRequest, tenantId: number | null) =>
  queryOptions({
    queryKey: templateKeys.run(id, req),
    queryFn: ({ signal }) => runTemplate(id, req, tenantId, signal),
    placeholderData: keepPreviousData,
    refetchInterval: refetchWhilePreparing,
  });

/** An operator's link carries the template's organisation, so it opens in the right one. */
export const templateHref = (t: TemplateSummary, operator: boolean) =>
  `/reports/t/${t.id}${operator && t.tenant_id !== null ? `?tenant_id=${t.tenant_id}` : ""}`;
