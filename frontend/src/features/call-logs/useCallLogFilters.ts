// Call-log filters live in the URL, so a filtered list can be bookmarked, shared and reloaded.
import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";
import { useUser } from "@/auth/auth";
import { toQueryString, type Query } from "@/lib/api";
import { DISPOSITIONS } from "@/lib/status";
import type { CallLogFilters, Disposition } from "@/types/api";

/** Filter params in display order (chips, URLs). */
export const FILTER_KEYS = [
  "q",
  "disposition",
  "flagged",
  "spam",
  "needs_attention",
  "return_calls",
  "meetings",
  "date_from",
  "date_to",
  "caller_id",
  "caller_name",
  "caller_company",
  "reference_number",
  "language",
  "tenant_id",
] as const satisfies ReadonlyArray<keyof CallLogFilters>;

export type FilterKey = (typeof FILTER_KEYS)[number];
export type TextFilterKey = "q" | "caller_id" | "caller_name" | "caller_company" | "reference_number";

/** Field labels, shared by the filter bar and the active-filter chips. */
export const FILTER_LABELS: Record<FilterKey, string> = {
  q: "Search",
  disposition: "Outcome",
  flagged: "Asked for instructions",
  spam: "Likely spam",
  needs_attention: "Needs attention",
  return_calls: "Return calls",
  meetings: "Meetings",
  date_from: "From",
  date_to: "To",
  caller_id: "Caller number",
  caller_name: "Caller name",
  caller_company: "Company",
  reference_number: "Reference",
  language: "Language",
  tenant_id: "Organisation",
};

/** Mirrors the Query(max_length=…) limits in backend/routers/call_logs.py, so a long URL can't 422. */
export const TEXT_FILTER_MAX: Record<TextFilterKey, number> = {
  q: 200,
  caller_id: 64,
  caller_name: 200,
  caller_company: 200,
  reference_number: 100,
};

const TEXT_KEYS = Object.keys(TEXT_FILTER_MAX) as TextFilterKey[];

/** "Real" YYYY-MM-DD dates only: 2026-02-30 and 2026-13-01 are dropped. */
export function isIsoDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [y, m, d] = value.split("-").map(Number) as [number, number, number];
  // setUTCFullYear, not Date.UTC: the latter maps years 0–99 to 1900–1999, and a date input
  // passes through "0002-…" while a year is being typed.
  const date = new Date(0);
  date.setUTCFullYear(y, m - 1, d);
  return y >= 1 && date.getUTCFullYear() === y && date.getUTCMonth() === m - 1 && date.getUTCDate() === d;
}

const isDisposition = (value: string): value is Disposition => Object.hasOwn(DISPOSITIONS, value);

/**
 * URL params -> filters, dropping anything the API would reject or that the user can't use:
 * blanks, an unknown outcome, impossible dates, a non-numeric organisation (or any organisation
 * for non-super-admins, whose results are scoped server-side anyway).
 */
export function parseCallLogFilters(params: URLSearchParams, canFilterTenant: boolean): CallLogFilters {
  const filters: CallLogFilters = {};
  for (const key of TEXT_KEYS) {
    const value = params.get(key)?.trim().slice(0, TEXT_FILTER_MAX[key]);
    if (value) filters[key] = value;
  }
  const disposition = params.get("disposition")?.trim();
  if (disposition && isDisposition(disposition)) filters.disposition = disposition;
  if (params.get("flagged")?.trim() === "true") filters.flagged = true;
  if (params.get("spam")?.trim() === "true") filters.spam = true;
  if (params.get("needs_attention")?.trim() === "true") filters.needs_attention = true;
  if (params.get("return_calls")?.trim() === "true") filters.return_calls = true;
  if (params.get("meetings")?.trim() === "true") filters.meetings = true;

  const from = params.get("date_from")?.trim();
  const to = params.get("date_to")?.trim();
  if (from && isIsoDate(from)) filters.date_from = from;
  // An inverted range can only come from a hand-edited URL: keep the start, drop the end.
  if (to && isIsoDate(to) && !(filters.date_from && to < filters.date_from)) filters.date_to = to;

  const language = params.get("language")?.trim();
  if (language && /^[a-z]{2}$/.test(language)) filters.language = language;

  const tenant = params.get("tenant_id")?.trim();
  if (canFilterTenant && tenant && /^\d{1,9}$/.test(tenant) && Number(tenant) > 0) filters.tenant_id = Number(tenant);
  return filters;
}

export function parsePage(value: string | null): number {
  return value && /^\d{1,6}$/.test(value) && Number(value) >= 1 ? Number(value) : 1;
}

/**
 * Filters (+ page when > 1) as a query object in a stable key order. Blank values are dropped by
 * toQueryString, so `setFilters({ q: "" })` removes the filter.
 */
function toQuery(filters: CallLogFilters, page = 1): Query {
  const query: Query = {};
  for (const key of FILTER_KEYS) {
    const value = filters[key];
    query[key] = typeof value === "string" ? value.trim() : value;
  }
  if (page > 1) query.page = page;
  return query;
}

export interface UpdateOptions {
  /** Replace the current history entry (typing) instead of pushing one (discrete choices). */
  replace?: boolean;
}

export function useCallLogFilters() {
  const user = useUser();
  const canFilterTenant = user.is_super_admin;
  const [searchParams, setSearchParams] = useSearchParams();

  const filters = useMemo(() => parseCallLogFilters(searchParams, canFilterTenant), [searchParams, canFilterTenant]);
  const page = parsePage(searchParams.get("page"));
  /** Normalised "?q=…&page=2" (or "") for links that should come back to this exact list. */
  const search = toQueryString(toQuery(filters, page));

  const write = useCallback(
    (next: CallLogFilters, nextPage: number, options: UpdateOptions = {}) => {
      const qs = toQueryString(toQuery(next, nextPage));
      setSearchParams(new URLSearchParams(qs), { replace: options.replace, preventScrollReset: true });
    },
    [setSearchParams],
  );

  /** Merge into the current filters; any filter change goes back to page 1. */
  const setFilters = useCallback(
    (partial: Partial<CallLogFilters>, options?: UpdateOptions) => write({ ...filters, ...partial }, 1, options),
    [filters, write],
  );
  const setPage = useCallback(
    (nextPage: number, options?: UpdateOptions) => write(filters, Math.max(1, Math.floor(nextPage)), options),
    [filters, write],
  );
  const clearAll = useCallback(() => write({}, 1), [write]);

  return {
    filters,
    page,
    search,
    setFilters,
    setPage,
    clearAll,
    activeCount: Object.keys(filters).length,
    canFilterTenant,
  };
}
