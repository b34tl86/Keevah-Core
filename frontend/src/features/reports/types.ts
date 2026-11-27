// The reports API's shapes, mirroring backend/schemas/reports.py, and the words the screens use for them.
// Plain constants only: the audit log imports REPORT_TITLES, so nothing here may pull in a page.

export type ReportKey =
  | "department_summary"
  | "messages_and_missed"
  | "put_through"
  | "call_detail"
  | "period_summary"
  | "peak_hours"
  | "top_callers"
  | "caller_history"
  | "spam_and_blocked"
  | "staff_dial_out";

/** The catalogue's order (backend/services/reports/registry.py). */
export const REPORT_KEYS: readonly ReportKey[] = [
  "department_summary", "messages_and_missed", "put_through", "call_detail", "period_summary", "peak_hours", "top_callers",
  "caller_history", "spam_and_blocked", "staff_dial_out",
];

/** The catalogue's titles; the only copy on the screen side (the audit log reads it too). */
export const REPORT_TITLES: Record<ReportKey, string> = {
  department_summary: "Department summary",
  messages_and_missed: "Messages and missed calls",
  put_through: "Put through",
  call_detail: "Call detail",
  period_summary: "Period summary",
  peak_hours: "Peak hours",
  top_callers: "Top and repeat callers",
  caller_history: "Caller history",
  spam_and_blocked: "Spam and blocked",
  staff_dial_out: "Staff dial-out",
};

export const isReportKey = (value: string): value is ReportKey => Object.hasOwn(REPORT_TITLES, value);

/** A report built from the person's own columns (POST /api/reports/custom); not in the catalogue. */
export const CUSTOM_TITLE = "Custom report";

/** A report's title by its key, the custom report's included; undefined for a key the screen doesn't know. */
export function reportTitle(key: ReportKey | "custom"): string;
export function reportTitle(key: string): string | undefined;
export function reportTitle(key: string): string | undefined {
  if (key === "custom") return CUSTOM_TITLE;
  return isReportKey(key) ? REPORT_TITLES[key] : undefined;
}

export type ReportRange = "today" | "yesterday" | "last_7_days" | "last_30_days" | "this_month" | "last_month" | "custom";

export const RANGE_LABELS: Record<ReportRange, string> = {
  today: "Today",
  yesterday: "Yesterday",
  last_7_days: "Last 7 days",
  last_30_days: "Last 30 days",
  this_month: "This month",
  last_month: "Last month",
  custom: "Custom dates",
};

export type ReportOutcome = "completed" | "transferred" | "voicemail" | "abandoned" | "blocked";

export const OUTCOME_LABELS: Record<ReportOutcome, string> = {
  completed: "Answered by Keeva",
  transferred: "Put through",
  voicemail: "Message taken",
  abandoned: "Abandoned",
  blocked: "Blocked",
};

/** The department filter's key for calls with no department. */
export const NO_DEPARTMENT = "none";

export interface ReportFilters {
  range: ReportRange;
  /** YYYY-MM-DD; used only for a custom range. */
  date_from: string | null;
  date_to: string | null;
  hours: "all" | "business" | "after";
  departments: string[];
  people: string[];
  outcomes: ReportOutcome[];
  caller_number: string | null;
  caller_match: "exact" | "starts_with";
  callers: "all" | "staff" | "outside";
  include_test: boolean;
  returned: "all" | "returned" | "not_returned";
  /** Whole seconds, 0–86,400. */
  min_seconds: number | null;
  max_seconds: number | null;
  needs_attention: boolean;
  flagged: boolean;
  spam: boolean;
  /** Super admins only: the organisation the report is about. */
  tenant_id: number | null;
  mask_numbers: boolean;
  /** 2–100 characters, matched anywhere in the caller's name, company or reference. Never saved in a template. */
  caller_name: string | null;
  caller_company: string | null;
  caller_reference: string | null;
  /** Wait during transfer, whole seconds, 0–86,400. */
  min_wait_seconds: number | null;
  max_wait_seconds: number | null;
  /** "HH:MM" on the organisation's clock; both or neither, never equal. A window may cross midnight (22:00–06:00). */
  time_from: string | null;
  time_to: string | null;
  /**
   * Caller numbers for one run only: never saved, queued or in the URL. The server leaves it out of every dump, so a
   * template's filters arrive without it.
   */
  number_list: string[];
  /** Period summary's totals. */
  period_by: "day" | "week" | "month";
}

export interface Card {
  key: string;
  label: string;
  value: number | null;
  display: string;
  note: string | null;
  tone: "neutral" | "good" | "bad";
}

export interface Series {
  key: string;
  label: string;
}

export interface BarRow {
  label: string;
  /** Counts in the order of StackedBars.series. */
  values: number[];
  total: number;
}

export interface StackedBars {
  title: string;
  series: Series[];
  rows: BarRow[];
}

export interface Heatmap {
  title: string;
  rows: string[];
  columns: string[];
  values: number[][];
}

export type ColumnKind = "text" | "int" | "percent" | "duration" | "datetime" | "bool";

export interface Column {
  key: string;
  label: string;
  kind: ColumnKind;
  sortable: boolean;
}

export interface Table {
  key: string;
  title: string;
  columns: Column[];
  rows: Record<string, unknown>[];
  total: Record<string, unknown> | null;
  total_rows: number;
  page: number;
  page_size: number;
  /** A grouped custom table's blocks on this page, in order; [] otherwise. */
  groups: GroupBlock[];
}

export interface ReportResult {
  key: string;
  title: string;
  subtitle: string;
  organisation: string;
  generated_by: string;
  /** Naive UTC, as the API sends datetimes. */
  generated_at: string;
  time_zone: string;
  period_label: string;
  chips: string[];
  cards: Card[];
  bars: StackedBars | null;
  heatmap: Heatmap | null;
  tables: Table[];
  truncated: boolean;
  /** Caller numbers are still being prepared: the header and chips, no figures yet. */
  preparing: boolean;
  /** A custom report's line chart, in place of the bars. */
  line: LineChart | null;
  /** The printed page; A4 landscape for every ready-made report. */
  page: PageSetup;
  /** A custom report's date and length formats; null keeps the screen's own. */
  formats: Formats | null;
  /** Downloads stop at this many rows (a custom report with summaries); null: the general limits. */
  download_limit: number | null;
}

export interface ReportRequest {
  filters: ReportFilters;
  page: number;
  page_size: number;
  sort: string | null;
  desc: boolean;
  /** A custom report's columns and layout; only with the "custom" key. */
  definition?: CustomDefinition;
}

export type ExportFormat = "pdf" | "xlsx" | "csv";

export interface ExportRequest {
  filters: ReportFilters;
  format: ExportFormat;
  /** The order on screen, so a download comes in it too. */
  sort: string | null;
  desc: boolean;
  definition?: CustomDefinition;
}

export type ExportStatus = "preparing" | "ready" | "failed" | "expired";

/** A background download (backend ExportOut). */
export interface ExportJob {
  id: string;
  report: string;
  title: string;
  format: ExportFormat;
  status: ExportStatus;
  rows: number;
  truncated: boolean;
  created_at: string;
  expires_at: string | null;
  error: string | null;
}

export interface ReportInfo {
  key: ReportKey;
  title: string;
  description: string;
}

export interface DepartmentOption {
  key: string;
  label: string;
}

export interface ReportCatalog {
  reports: ReportInfo[];
  departments: DepartmentOption[];
  people: string[];
  can_export: boolean;
  /** The custom report's fields this person may choose, in the catalogue's order. */
  fields: FieldInfo[];
}

/** Whether any of the result's tables has a row. */
export const hasRows = (result: ReportResult | undefined) => result?.tables.some((table) => table.total_rows > 0) ?? false;

// The custom report builder (backend/schemas/report_builder.py and services/reports/fields.py).

export type GroupBy = "none" | "hour" | "day" | "week" | "month" | "department" | "person" | "caller" | "outcome";
export type Layout = "table" | "summary" | "chart_and_table";
export type DateFormat = "d mmm yyyy" | "dd/mm/yyyy" | "yyyy-mm-dd";
export type DurationFormat = "m:ss" | "h:mm:ss" | "seconds";

export interface ColumnChoice {
  field: string;
  /** The person's own heading; null uses the field's label. */
  label: string | null;
}

export interface CustomDefinition {
  version: 1;
  columns: ColumnChoice[];
  group_by: GroupBy;
  /** One of the chosen fields; null is newest first. */
  sort: string | null;
  desc: boolean;
  layout: Layout;
  chart: "bars" | "line";
  orientation: "portrait" | "landscape";
  paper: "a4" | "letter";
  date_format: DateFormat;
  duration_format: DurationFormat;
}

/** A field the builder offers (the catalogue's fields). */
export interface FieldInfo {
  key: string;
  label: string;
  kind: ColumnKind;
  sortable: boolean;
  aggregate: "sum" | "count_true" | null;
  /** Summaries and action items: a report with them stops downloads at 5,000 rows. */
  encrypted: boolean;
}

/** One group's rows on a page of a grouped table: rows[start, start + count). */
export interface GroupBlock {
  label: string;
  start: number;
  count: number;
  /** The group began on an earlier page. */
  continued: boolean;
  /** Set where the group ends on this page. */
  subtotal: Record<string, unknown> | null;
}

export interface LineChart {
  title: string;
  points: { label: string; value: number }[];
}

export interface PageSetup {
  orientation: "portrait" | "landscape";
  paper: "a4" | "letter";
}

export interface Formats {
  date: DateFormat;
  duration: DurationFormat;
}

/** The server's limits (fields.MAX_COLUMNS, MAX_LABEL). */
export const MAX_COLUMNS = 30;
export const MAX_LABEL = 60;

/** A new custom report: when, who, what came of it and how long; the rest as the server defaults it. */
export const DEFAULT_DEFINITION: CustomDefinition = {
  version: 1,
  columns: [
    { field: "started_at", label: null },
    { field: "caller_name", label: null },
    { field: "disposition", label: null },
    { field: "duration_seconds", label: null },
  ],
  group_by: "none",
  sort: null,
  desc: true,
  layout: "table",
  chart: "bars",
  orientation: "landscape",
  paper: "a4",
  date_format: "d mmm yyyy",
  duration_format: "m:ss",
};
