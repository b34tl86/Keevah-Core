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
}

export interface ReportRequest {
  filters: ReportFilters;
  page: number;
  page_size: number;
  sort: string | null;
  desc: boolean;
}

export type ExportFormat = "pdf" | "xlsx" | "csv";

export interface ExportRequest {
  filters: ReportFilters;
  format: ExportFormat;
  /** The order on screen, so a download comes in it too. */
  sort: string | null;
  desc: boolean;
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
}

/** Whether any of the result's tables has a row. */
export const hasRows = (result: ReportResult | undefined) => result?.tables.some((table) => table.total_rows > 0) ?? false;
