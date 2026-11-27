// A report's filters as chips, worded exactly as the server's filter_chips (backend/services/reports/filters.py),
// so the screen, the print view and the PDF read the same.
import { departmentLabel } from "@/features/dashboard/breakdowns";
import { isPreset, type PeriodParams, type Preset } from "@/features/dashboard/period";
import { formatDuration } from "./format";
import { countNumbers } from "./numberList";
import { DEFAULT_FILTERS } from "./useReportFilters";
import {
  NO_DEPARTMENT,
  OUTCOME_LABELS,
  RANGE_LABELS,
  type DepartmentOption,
  type ReportFilters,
  type ReportKey,
  type ReportRange,
} from "./types";

export type ChipKind =
  | "date"
  | "period_by"
  | "hours"
  | "time_of_day"
  | "departments"
  | "people"
  | "outcomes"
  | "caller_number"
  | "number_list"
  | "caller_name"
  | "caller_company"
  | "caller_reference"
  | "callers"
  | "test_calls"
  | "returned"
  | "length"
  | "wait"
  | "needs_attention"
  | "flagged"
  | "spam"
  | "mask"
  | "organisation";

/** The server's order. */
export const CHIP_ORDER: readonly ChipKind[] = [
  "date",
  "period_by",
  "hours",
  "time_of_day",
  "departments",
  "people",
  "outcomes",
  "caller_number",
  "number_list",
  "caller_name",
  "caller_company",
  "caller_reference",
  "callers",
  "test_calls",
  "returned",
  "length",
  "wait",
  "needs_attention",
  "flagged",
  "spam",
  "mask",
  "organisation",
];

/** Each filter's name, in the Add filter menu and its editor's label. */
export const CHIP_NAMES: Record<ChipKind, string> = {
  date: "Date",
  period_by: "Totals by",
  hours: "Hours",
  time_of_day: "Time of day",
  departments: "Departments",
  people: "Person",
  outcomes: "Outcomes",
  caller_number: "Caller number",
  number_list: "Caller numbers",
  caller_name: "Caller name",
  caller_company: "Company",
  caller_reference: "Reference",
  callers: "Callers",
  test_calls: "Test calls",
  returned: "Messages",
  length: "Call length",
  wait: "Wait during transfer",
  needs_attention: "Needs attention",
  flagged: "Asked for instructions",
  spam: "Likely spam",
  mask: "Mask caller numbers",
  organisation: "Organisation",
};

export interface ChipContext {
  /** The catalogue's departments, as the server lists them for this person. */
  departments: DepartmentOption[];
  /** Every organisation, for operators; empty for members. */
  tenantNames: Map<number, string>;
  /** A super admin, who chooses the organisation. */
  operator: boolean;
  /** The report the chips are for: Period summary alone has Totals by. */
  reportKey: ReportKey;
  /** The organisation's country code for local numbers, when the screen knows it; else the server's default (971). */
  countryCode?: string | null;
}

/** The filters that switch on with nothing more to choose: added from the menu at once. */
export const SWITCHES = {
  needs_attention: "needs_attention",
  flagged: "flagged",
  spam: "spam",
  mask: "mask_numbers",
} as const satisfies Partial<Record<ChipKind, keyof ReportFilters>>;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "24 Nov 2026", "18–24 Nov 2026", "28 Oct – 3 Nov 2026", "28 Dec 2026 – 3 Jan 2027": the server's period label. */
function datesLabel(from: string, to: string): string {
  const [y1, m1, d1] = from.split("-").map(Number) as [number, number, number];
  const [y2, m2, d2] = to.split("-").map(Number) as [number, number, number];
  const M1 = MONTHS[m1 - 1];
  const M2 = MONTHS[m2 - 1];
  if (from === to) return `${d1} ${M1} ${y1}`;
  if (y1 === y2 && M1 === M2) return `${d1}–${d2} ${M2} ${y2}`;
  if (y1 === y2) return `${d1} ${M1} – ${d2} ${M2} ${y2}`;
  return `${d1} ${M1} ${y1} – ${d2} ${M2} ${y2}`;
}

const NOT_DIGIT = /\P{Nd}/gu;

/**
 * Any value with digits down to its last three ("•••101", "050.123.4567" -> "•••567"); one without ("anonymous") as
 * given. Digits in any script (\p{Nd}), as the server's mask_number (str.isdecimal).
 */
export function maskNumber(n: string): string {
  const digits = [...n.replace(NOT_DIGIT, "")];
  return digits.length ? `•••${digits.slice(-3).join("")}` : n;
}

function departmentName(key: string, ctx: ChipContext): string {
  if (key === NO_DEPARTMENT) return "No department";
  return ctx.departments.find((d) => d.key === key)?.label ?? departmentLabel(key);
}

/** Date, departments, person and test calls always show, Totals by on Period summary, and the organisation for
 *  operators; they have no Remove. */
export function alwaysShown(kind: ChipKind, ctx: ChipContext): boolean {
  return kind === "date" || kind === "departments" || kind === "people" || kind === "test_calls"
    || (kind === "period_by" && ctx.reportKey === "period_summary")
    || (kind === "organisation" && ctx.operator);
}

/** Never added from the menu: chosen in their always-shown chip, or not for this person or report. */
const NEVER_ADDED: ReadonlySet<ChipKind> = new Set(["organisation", "period_by"]);

function isSet(kind: ChipKind, f: ReportFilters): boolean {
  switch (kind) {
    case "hours": return f.hours !== "all";
    case "time_of_day": return f.time_from !== null && f.time_to !== null;
    case "outcomes": return f.outcomes.length > 0;
    case "caller_number": return !!f.caller_number;
    // A template's filters come without a list (the server never dumps one).
    case "number_list": return ((f.number_list as string[] | undefined) ?? []).length > 0;
    case "caller_name": return !!f.caller_name;
    case "caller_company": return !!f.caller_company;
    case "caller_reference": return !!f.caller_reference;
    case "callers": return f.callers !== "all";
    case "returned": return f.returned !== "all";
    case "length": return f.min_seconds !== null || f.max_seconds !== null;
    case "wait": return f.min_wait_seconds !== null || f.max_wait_seconds !== null;
    case "needs_attention":
    case "flagged":
    case "spam":
    case "mask":
      return f[SWITCHES[kind]];
    default: return false; // the always-shown ones
  }
}

/** "1,200", as the server's number_text. */
const COUNT = new Intl.NumberFormat("en-US");

/** The call length and wait chips, as the server's _call_length and wait_text. */
function rangeText(name: string, min: number | null, max: number | null): string {
  if (min !== null && max !== null) return `${name}: ${formatDuration(min)}–${formatDuration(max)}`;
  if (min !== null) return `${name}: at least ${formatDuration(min)}`;
  return `${name}: at most ${formatDuration(max)}`;
}

/** One chip's words. */
export function chipText(kind: ChipKind, f: ReportFilters, ctx: ChipContext): string {
  switch (kind) {
    case "date":
      return `Date: ${f.range === "custom" && f.date_from && f.date_to
        ? datesLabel(f.date_from, f.date_to) : RANGE_LABELS[f.range].toLowerCase()}`;
    case "period_by":
      return `Totals by ${f.period_by}`;
    case "time_of_day":
      return `Time of day: ${f.time_from ?? ""}–${f.time_to ?? ""}`;
    case "hours":
      return f.hours === "business" ? "Business hours only" : f.hours === "after" ? "After hours only" : "All hours";
    case "departments": {
      if (f.departments.length) return `Departments: ${f.departments.map((d) => departmentName(d, ctx)).join(", ")}`;
      const n = ctx.departments.filter((d) => d.key !== NO_DEPARTMENT).length;
      return n ? `Departments: all (${n})` : "Departments: all";
    }
    case "people":
      if (!f.people.length) return "Person: any";
      return `${f.people.length === 1 ? "Person" : "People"}: ${f.people.join(", ")}`;
    case "outcomes":
      return `Outcomes: ${f.outcomes.map((o) => OUTCOME_LABELS[o]).join(", ")}`;
    case "caller_number": {
      const number = f.caller_number ?? "";
      const shown = f.mask_numbers ? maskNumber(number) : number;
      return f.caller_match === "starts_with" ? `Caller number starts with ${shown}` : `Caller number: ${shown}`;
    }
    case "number_list":
      // The server's count: each number in standard form once, as it will match them (F21).
      return `Caller numbers: list of ${COUNT.format(countNumbers(f.number_list, ctx.countryCode))}`;
    case "caller_name":
      return `Caller name contains ${f.caller_name ?? ""}`;
    case "caller_company":
      return `Company contains ${f.caller_company ?? ""}`;
    case "caller_reference":
      return `Reference contains ${f.caller_reference ?? ""}`;
    case "callers":
      return f.callers === "staff" ? "Staff only" : f.callers === "outside" ? "Outside callers only" : "All callers";
    case "test_calls":
      return f.include_test ? "Includes test calls" : "Excludes test calls";
    case "returned":
      return `Messages: ${f.returned === "not_returned" ? "not returned" : f.returned === "returned" ? "returned" : "all"}`;
    case "length":
      return rangeText("Call length", f.min_seconds, f.max_seconds);
    case "wait":
      return rangeText("Wait", f.min_wait_seconds, f.max_wait_seconds);
    case "needs_attention":
      return "Needs attention";
    case "flagged":
      return "Asked for instructions";
    case "spam":
      return "Likely spam";
    case "mask":
      return "Caller numbers masked";
    case "organisation":
      if (f.tenant_id === null) return ctx.tenantNames.size ? `Organisation: all (${ctx.tenantNames.size})` : "Organisation: all";
      return `Organisation: ${ctx.tenantNames.get(f.tenant_id) ?? "…"}`;
  }
}

/** The chips to show, in the server's order: the always-shown ones and whatever is set. */
export function activeChips(filters: ReportFilters, ctx: ChipContext): { kind: ChipKind; text: string }[] {
  return CHIP_ORDER.filter((kind) => alwaysShown(kind, ctx) || isSet(kind, filters))
    .map((kind) => ({ kind, text: chipText(kind, filters, ctx) }));
}

/** What Add filter offers: the filters that aren't always shown and aren't set. The organisation is never added:
 *  an operator always has its chip, a member never chooses one. Nor is Totals by: Period summary always shows it,
 *  and no other report has it. */
export function availableChips(filters: ReportFilters, ctx: ChipContext): ChipKind[] {
  return CHIP_ORDER.filter((kind) => !NEVER_ADDED.has(kind) && !alwaysShown(kind, ctx) && !isSet(kind, filters));
}

const CLEARED: Record<ChipKind, Partial<ReportFilters>> = {
  date: { range: DEFAULT_FILTERS.range, date_from: null, date_to: null },
  period_by: { period_by: "day" },
  hours: { hours: "all" },
  time_of_day: { time_from: null, time_to: null },
  departments: { departments: [] },
  people: { people: [] },
  outcomes: { outcomes: [] },
  caller_number: { caller_number: null, caller_match: "exact" },
  number_list: { number_list: [] },
  caller_name: { caller_name: null },
  caller_company: { caller_company: null },
  caller_reference: { caller_reference: null },
  callers: { callers: "all" },
  test_calls: { include_test: false },
  returned: { returned: "all" },
  length: { min_seconds: null, max_seconds: null },
  wait: { min_wait_seconds: null, max_wait_seconds: null },
  needs_attention: { needs_attention: false },
  flagged: { flagged: false },
  spam: { spam: false },
  mask: { mask_numbers: false },
  // Departments and people belong to an organisation: a new one starts without them.
  organisation: { tenant_id: null, departments: [], people: [] },
};

/** The filters that take a chip back to its default. */
export const clearChip = (kind: ChipKind): Partial<ReportFilters> => ({ ...CLEARED[kind] });

const PRESET_RANGES: Record<Preset, ReportRange> = {
  today: "today",
  yesterday: "yesterday",
  "7d": "last_7_days",
  "30d": "last_30_days",
};

/** The dashboard calendar's choice (R23): its dates as a custom range, or its preset as the matching range. */
export function periodFilters(p: PeriodParams): Partial<ReportFilters> {
  if (isPreset(p)) return { range: PRESET_RANGES[p.range], date_from: null, date_to: null };
  return { range: "custom", date_from: p.from, date_to: p.to };
}
