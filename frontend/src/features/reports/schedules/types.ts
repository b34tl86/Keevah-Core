// What the schedules API sends and takes (backend/schemas/report_schedules.py).

export type Every = "day" | "week" | "month";
export type Delivery = "link" | "attachment";
export type ScheduleFormat = "pdf" | "xlsx" | "csv";

/** Why a schedule is paused (PAUSE_REASONS in backend/services/reports/schedules.py). */
export type PauseReason =
  | "by_owner"
  | "owner_access"
  | "template_hidden"
  | "template_changed"
  | "missing_department"
  | "unreadable"
  | "range"
  | "failures"
  | "no_recipients";

/** A person a report can go to. `email` is null for everyone but yourself, unless you may view members. */
export type ScheduleRecipient = {
  membership_id: number;
  name: string;
  email: string | null;
  is_you: boolean;
  can_open: boolean;
};

/** Who can be chosen, and the organisation the schedule's times are in. */
export type RecipientOptions = { people: ScheduleRecipient[]; attachments_allowed: boolean; organisation: string; time_zone: string };

/** The latest run. Its reason is a code, set when a skipped or failed run sent nothing (or stopped). */
export type ScheduleRun = { at: string; status: string; reason: string | null; sent: number; skipped: number; failed: number };

export type Schedule = {
  id: number;
  template_id: number;
  template_name: string;
  every: Every;
  at: string; // "HH:MM" in time_zone
  weekday: number; // 0 = Monday
  monthday: number; // 1 to 28
  time_zone: string;
  delivery: Delivery;
  format: ScheduleFormat;
  recipients: ScheduleRecipient[];
  status: "active" | "paused";
  paused_reason: PauseReason | null;
  next_run_at: string | null;
  last_run: ScheduleRun | null;
  send_now_pending: boolean;
};

export type ScheduleChange = {
  every: Every;
  at: string;
  weekday: number;
  monthday: number;
  delivery: Delivery;
  format: ScheduleFormat;
  recipients: number[]; // membership ids
};

export type ScheduleCreate = ScheduleChange & { template_id: number };

/** One row of "Report emails" on the account page: a schedule that sends to you. */
export type ReportEmail = {
  id: number;
  organisation: string;
  template_name: string;
  every: Every;
  at: string;
  weekday: number;
  monthday: number;
  owner_name: string;
};
