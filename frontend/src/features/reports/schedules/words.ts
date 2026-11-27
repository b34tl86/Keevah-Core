// The words for scheduled report emails, shared by the template page and the account page.
import type { Delivery, Every, PauseReason, ScheduleFormat } from "./types";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export const EVERY_TEXT: Record<Every, string> = { day: "Every day", week: "Every week", month: "Every month" };

export const DELIVERY_TEXT: Record<Delivery, string> = { link: "A link to the report", attachment: "The report attached" };

export const FORMAT_TEXT: Record<ScheduleFormat, string> = { pdf: "PDF", xlsx: "Excel", csv: "CSV" };

export function cadenceText(s: { every: Every; at: string; weekday: number; monthday: number }): string {
  if (s.every === "day") return `Daily at ${s.at}`;
  if (s.every === "week") return `Weekly on ${DAYS[s.weekday] ?? DAYS[0]} at ${s.at}`;
  return `Monthly on day ${s.monthday} at ${s.at}`;
}

export const PAUSE_TEXT: Record<PauseReason, string> = {
  by_owner: "Paused",
  owner_access: "Paused: you can't schedule this report any more",
  template_hidden: "Paused: you can no longer open the template",
  template_changed: "Paused: someone else changed the template. Check it, then resume.",
  missing_department: "Paused: the template names a department that no longer exists",
  unreadable: "Paused: the template's saved settings can no longer be read. Edit it, then resume.",
  range: "Paused: the template's dates can't be sent on this schedule",
  failures: "Paused after 3 failed sends in a row",
  no_recipients: "Paused: nobody is left to send it to",
};

/** A pause in the activity log, which anyone with access may read: about the owner, never "you". */
export const PAUSE_AUDIT_TEXT: Record<PauseReason, string> = {
  by_owner: "Paused by the owner",
  owner_access: "Paused: the owner can't schedule this report any more",
  template_hidden: "Paused: the owner can no longer open the template",
  template_changed: "Paused: someone other than the owner changed the template",
  missing_department: "Paused: the template names a department that no longer exists",
  unreadable: "Paused: the template's saved settings can no longer be read",
  range: "Paused: the template's dates can't be sent on this schedule",
  failures: "Paused after 3 failed sends in a row",
  no_recipients: "Paused: nobody is left to send it to",
};

/**
 * Why a run, or one recipient, was skipped or failed. Every pause code can be a run's reason too (a run ended by a
 * pause keeps it), so they are all here; then the skip and failure codes the server writes.
 */
export const REASON_TEXT: Record<string, string> = {
  ...PAUSE_TEXT,
  organisation_off: "Scheduled reports are switched off for this organisation",
  interrupted: "Interrupted by a restart",
  send_failed: "The mail couldn't be sent",
  no_access: "They can't open this report any more",
  no_reports_view: "They can't view reports any more",
  template_not_shared: "The template isn't shared with them any more",
  inactive: "They're no longer an active member",
  erased_during_build: "Caller data was erased while the report was being made",
  no_server: "No mail server is set up",
  no_tls: "The mail server isn't encrypted",
  no_calls_view: "They can't view call logs any more",
  preparing: "Caller numbers were still being prepared",
  // Delivery downgrades: the copy went, as a link instead of an attachment
  no_export: "Sent as a link: they can't download reports",
  domain: "Sent as a link: their address isn't on the list of allowed attachment domains",
  too_large: "Sent as a link: the file was too large to attach",
};

/** "Next: Mon 30 Nov, 08:00": the server's UTC time, in the organisation's zone. */
export function nextRunText(iso: string, zone: string): string {
  const stamp = /(?:Z|[+-]\d\d:?\d\d)$/.test(iso) ? iso : `${iso}Z`; // the server's stamps are UTC, unmarked
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: zone,
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(stamp));
  const at = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `Next: ${at("weekday")} ${at("day")} ${at("month")}, ${at("hour")}:${at("minute")}`;
}
