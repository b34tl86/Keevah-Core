// A report's filters, page and sort live in the URL, so a report can be bookmarked, shared and reloaded.
// Anything the API would reject, or the person can't use, is dropped on the way in: a hand-edited URL never 422s.
import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";
import { useUser } from "@/auth/auth";
import { isIsoDate, parsePage } from "@/features/call-logs/useCallLogFilters";
import { MAX_DAYS } from "@/features/dashboard/period";
import { NO_DEPARTMENT, OUTCOME_LABELS, RANGE_LABELS, type ReportFilters, type ReportOutcome, type ReportRange, type ReportRequest } from "./types";

export const REPORT_PAGE_SIZE = 50;

/** Matches ReportFilters' defaults in backend/schemas/reports.py. */
export const DEFAULT_FILTERS: ReportFilters = {
  range: "last_7_days",
  date_from: null,
  date_to: null,
  hours: "all",
  departments: [],
  people: [],
  outcomes: [],
  caller_number: null,
  caller_match: "exact",
  callers: "all",
  include_test: false,
  returned: "all",
  min_seconds: null,
  max_seconds: null,
  needs_attention: false,
  flagged: false,
  spam: false,
  tenant_id: null,
  mask_numbers: false,
  caller_name: null,
  caller_company: null,
  caller_reference: null,
  min_wait_seconds: null,
  max_wait_seconds: null,
  time_from: null,
  time_to: null,
  number_list: [],
  period_by: "day",
};

/** The URL's order; every filter is a key here but the number list, which never goes in the URL. */
const FILTER_ORDER = [
  "range",
  "date_from",
  "date_to",
  "hours",
  "time_from",
  "time_to",
  "departments",
  "people",
  "outcomes",
  "caller_number",
  "caller_match",
  "caller_name",
  "caller_company",
  "caller_reference",
  "callers",
  "include_test",
  "returned",
  "min_seconds",
  "max_seconds",
  "min_wait_seconds",
  "max_wait_seconds",
  "needs_attention",
  "flagged",
  "spam",
  "tenant_id",
  "mask_numbers",
  "period_by",
] as const satisfies ReadonlyArray<Exclude<keyof ReportFilters, "number_list">>;

// The API's limits (backend/schemas/reports.py), so a long URL can't 422.
const MAX_ITEMS = 50;
const MAX_DEPARTMENT = 64;
const MAX_PERSON = 120;
const MAX_CALLER_NUMBER = 64;
const MAX_SECONDS = 86_400;
const MIN_TEXT = 2;
const MAX_TEXT = 100;
const TIME_OF_DAY = /^([01]\d|2[0-3]):[0-5]\d$/; // TimeOfDay in backend/schemas/reports.py
// Call detail's sortable columns (SORTABLE in backend/services/reports/call_detail.py); no other report sorts.
// Every column here whose value is a caller number must also be in MASKED_UNSORTABLE below.
const SORTABLE = new Set([
  "started_at", "caller_id", "caller_name", "caller_company", "disposition", "duration_seconds", "department",
  "put_through_to", "transfer_wait_seconds", "returned_at",
]);
// Columns the server won't sort by while numbers are masked (MASKED_UNSORTABLE in call_detail.py): the order would give them away.
const MASKED_UNSORTABLE = new Set(["caller_id"]);
// Custom dates the server takes (FIRST_DAY and LAST_DAY in backend/schemas/reports.py).
const FIRST_DAY = "2000-01-01";
const LAST_DAY = "2099-12-31";
const DAY_MS = 86_400_000;

export interface ReportView {
  page: number;
  sort: string | null;
  desc: boolean;
}

const DEFAULT_VIEW: ReportView = { page: 1, sort: null, desc: true };

function oneOf<T extends string>(value: string | null, allowed: readonly T[], fallback: T): T {
  const v = value?.trim();
  return v && (allowed as readonly string[]).includes(v) ? (v as T) : fallback;
}

/** Repeated params, trimmed, without blanks, over-long items or repeats, at most MAX_ITEMS. */
function list(params: URLSearchParams, key: string, maxLength: number): string[] {
  const items = params.getAll(key).map((v) => v.trim()).filter((v) => v && v.length <= maxLength);
  return [...new Set(items)].slice(0, MAX_ITEMS);
}

function seconds(value: string | null): number | null {
  const v = value?.trim();
  return v && /^\d{1,5}$/.test(v) && Number(v) <= MAX_SECONDS ? Number(v) : null;
}

/** A text filter (caller name, company, reference), trimmed, kept at 2–100 characters as the server takes. */
function text(value: string | null): string | null {
  const v = value?.trim() ?? "";
  return v.length >= MIN_TEXT && v.length <= MAX_TEXT ? v : null;
}

/** "HH:MM", or null. */
function timeOfDay(value: string | null): string | null {
  const v = value?.trim() ?? "";
  return TIME_OF_DAY.test(v) ? v : null;
}

/** A longest under the shortest can only come from a hand-edited URL: keep the shortest. */
const longest = (min: number | null, max: number | null) => (max !== null && min !== null && max < min ? null : max);

const daysBetween = (from: string, to: string) => (Date.parse(to) - Date.parse(from)) / DAY_MS + 1;

const RANGES = Object.keys(RANGE_LABELS) as ReportRange[];
const OUTCOMES = Object.keys(OUTCOME_LABELS) as ReportOutcome[];

/**
 * URL params -> filters. A custom range keeps its dates only when they make a real range of at most MAX_DAYS
 * within 2000–2099 (otherwise the default range); a department-limited member keeps only their own departments
 * (the server narrows the same way, R17); only a super admin names an organisation.
 */
export function parseReportFilters(
  params: URLSearchParams,
  opts: { canFilterTenant: boolean; departments: string[] | null },
): ReportFilters {
  const filters: ReportFilters = { ...DEFAULT_FILTERS };

  const range = oneOf(params.get("range"), RANGES, DEFAULT_FILTERS.range);
  if (range === "custom") {
    const from = params.get("date_from")?.trim() ?? "";
    const to = params.get("date_to")?.trim() ?? "";
    const inRange = FIRST_DAY <= from && from <= to && to <= LAST_DAY; // ISO dates sort as text
    if (isIsoDate(from) && isIsoDate(to) && inRange && daysBetween(from, to) <= MAX_DAYS) {
      Object.assign(filters, { range, date_from: from, date_to: to });
    }
  } else {
    filters.range = range;
  }

  filters.hours = oneOf(params.get("hours"), ["all", "business", "after"], DEFAULT_FILTERS.hours);
  let departments = list(params, "departments", MAX_DEPARTMENT);
  if (opts.departments !== null) {
    const own = opts.departments;
    departments = departments.filter((d) => d !== NO_DEPARTMENT && own.includes(d));
  }
  filters.departments = departments;
  filters.people = list(params, "people", MAX_PERSON);
  filters.outcomes = [...new Set(params.getAll("outcomes").map((v) => v.trim()))].filter((v): v is ReportOutcome =>
    (OUTCOMES as string[]).includes(v),
  );

  filters.caller_number = params.get("caller_number")?.trim().slice(0, MAX_CALLER_NUMBER) || null;
  filters.caller_match = oneOf(params.get("caller_match"), ["exact", "starts_with"], DEFAULT_FILTERS.caller_match);
  filters.callers = oneOf(params.get("callers"), ["all", "staff", "outside"], DEFAULT_FILTERS.callers);
  filters.returned = oneOf(params.get("returned"), ["all", "returned", "not_returned"], DEFAULT_FILTERS.returned);

  filters.min_seconds = seconds(params.get("min_seconds"));
  filters.max_seconds = longest(filters.min_seconds, seconds(params.get("max_seconds")));
  filters.min_wait_seconds = seconds(params.get("min_wait_seconds"));
  filters.max_wait_seconds = longest(filters.min_wait_seconds, seconds(params.get("max_wait_seconds")));

  filters.caller_name = text(params.get("caller_name"));
  filters.caller_company = text(params.get("caller_company"));
  filters.caller_reference = text(params.get("caller_reference"));

  // Both times or neither, and never the same (the server refuses each).
  const from = timeOfDay(params.get("time_from"));
  const to = timeOfDay(params.get("time_to"));
  if (from !== null && to !== null && from !== to) Object.assign(filters, { time_from: from, time_to: to });

  filters.period_by = oneOf(params.get("period_by"), ["day", "week", "month"], DEFAULT_FILTERS.period_by);
  // number_list stays [] (DEFAULT_FILTERS): a list is never read from the URL.

  for (const key of ["include_test", "needs_attention", "flagged", "spam", "mask_numbers"] as const) {
    filters[key] = params.get(key)?.trim() === "true";
  }

  const tenant = params.get("tenant_id")?.trim();
  if (opts.canFilterTenant && tenant && /^\d{1,9}$/.test(tenant) && Number(tenant) > 0) filters.tenant_id = Number(tenant);
  return filters;
}

/** URL params -> page (at most 999,999), sort (a column the server sorts by, and not a number while masked) and direction (descending unless desc=false). */
export function parseReportView(params: URLSearchParams, masked = false): ReportView {
  const sort = params.get("sort")?.trim() ?? "";
  return {
    page: parsePage(params.get("page")),
    sort: SORTABLE.has(sort) && !(masked && MASKED_UNSORTABLE.has(sort)) ? sort : null,
    desc: params.get("desc")?.trim() !== "false",
  };
}

/** Filters and view -> URL params: only what differs from the defaults, in a stable order. */
export function reportSearchParams(filters: ReportFilters, view: Partial<ReportView> = {}): URLSearchParams {
  const params = new URLSearchParams();
  for (const key of FILTER_ORDER) {
    // Dates left over from an earlier custom range mean nothing to any other range.
    if ((key === "date_from" || key === "date_to") && filters.range !== "custom") continue;
    const value = filters[key];
    if (Array.isArray(value)) {
      for (const item of value) params.append(key, item);
    } else if (value !== null && value !== DEFAULT_FILTERS[key]) {
      params.set(key, String(value));
    }
  }
  const { page = 1, sort = null, desc = true } = view;
  if (page > 1) params.set("page", String(page));
  if (sort) params.set("sort", sort);
  if (!desc) params.set("desc", "false");
  return params;
}

export interface UpdateOptions {
  /** Replace the current history entry (typing) instead of pushing one (discrete choices). */
  replace?: boolean;
}

export function useReportFilters() {
  const user = useUser();
  const canFilterTenant = user.is_super_admin;
  const departments = user.active?.departments ?? null;
  const [searchParams, setSearchParams] = useSearchParams();

  const filters = useMemo(
    () => parseReportFilters(searchParams, { canFilterTenant, departments }),
    [searchParams, canFilterTenant, departments],
  );
  const view = useMemo(() => parseReportView(searchParams, filters.mask_numbers), [searchParams, filters.mask_numbers]);
  const request = useMemo<ReportRequest>(
    () => ({ filters, page: view.page, page_size: REPORT_PAGE_SIZE, sort: view.sort, desc: view.desc }),
    [filters, view],
  );

  const write = useCallback(
    (next: ReportFilters, nextView: Partial<ReportView>, options: UpdateOptions = {}) =>
      setSearchParams(reportSearchParams(next, nextView), { replace: options.replace, preventScrollReset: true }),
    [setSearchParams],
  );

  /** Merge into the current filters; a filter change goes back to page 1 and keeps the sort. */
  const setFilters = useCallback(
    (partial: Partial<ReportFilters>, options?: UpdateOptions) =>
      write({ ...filters, ...partial }, { sort: view.sort, desc: view.desc }, options),
    [filters, view, write],
  );
  const setPage = useCallback(
    (page: number) => write(filters, { ...view, page: Math.max(1, Math.floor(page)) }),
    [filters, view, write],
  );
  /** Sorting by the same column again flips the direction; a new column starts descending. Either goes to page 1. */
  const setSort = useCallback(
    (key: string) => write(filters, { sort: key, desc: key === view.sort ? !view.desc : true }),
    [filters, view, write],
  );
  /** Back to the defaults, keeping a super admin's organisation. */
  const clearAll = useCallback(
    () => write({ ...DEFAULT_FILTERS, tenant_id: filters.tenant_id }, DEFAULT_VIEW),
    [filters.tenant_id, write],
  );

  return { filters, view, request, setFilters, setPage, setSort, clearAll, canFilterTenant };
}
