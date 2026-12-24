// Plain-language wording for audit events. Unknown actions fall back to a readable form of their
// name, so events added later (for example organisation changes) still display sensibly.
import { formatDateTimeWithZone, humanize } from "@/lib/format";
import { formatUaeNational } from "@/lib/phone";
import { reportTitle } from "@/features/reports/types";
import { FORMAT_TEXT, PAUSE_AUDIT_TEXT } from "@/features/reports/schedules/words";
import { departmentLabel, deliveryReason } from "@/features/call-logs/copy";
import type { AuditEvent, AuditOutcome } from "./api";
import type { Tone } from "@/lib/status";
import { THEMES } from "@/theme/themes";
import { slotLabel, typefaceLabel } from "@/features/branding/typefaces";
import { staffShareModeLabel } from "@/features/settings/staff-sharing";

const LABELS: Record<string, string> = {
  "auth.login": "Signed in",
  "auth.login_failed": "Sign-in failed",
  "auth.login_blocked": "Sign-in blocked (account locked)",
  "auth.logout": "Signed out",
  "auth.password_changed": "Changed their password",
  "auth.password_change_failed": "Password change failed",
  "auth.sessions_revoked": "Signed out their other devices",
  "auth.session_revoked": "Signed out a device",
  "auth.profile_updated": "Changed their profile",
  "auth.email_change_requested": "Asked to change their email",
  "auth.email_changed": "Changed their email",
  "auth.email_change_failed": "Email change failed",
  "auth.password_reset_requested": "Asked for a password reset code",
  "auth.password_reset_completed": "Reset password by email",
  "auth.password_reset_failed": "Password reset failed",
  "auth.two_step_enabled": "Turned on two-step sign-in",
  "auth.two_step_disabled": "Turned off two-step sign-in",
  "auth.two_step_failed": "Entered a wrong two-step code",
  "auth.two_step_change_failed": "Two-step change failed",
  "auth.recovery_codes_regenerated": "Created new recovery codes",
  "auth.recovery_code_used": "Signed in with a recovery code",
  "user.created": "Added a user",
  "user.updated": "Changed a user",
  "user.password_reset": "Reset a user's password",
  "user.two_step_reset": "Reset two-step sign-in",
  "user.deactivated": "Deactivated a user",
  "user.deleted": "Deleted an account",
  "user.access_changed": "Changed what someone can see or do",
  "platform.defaults_updated": "Changed what new organisations start with",
  "user.reactivated": "Reactivated a user",
  "user.invited": "Invited a user",
  "user.invite_resent": "Sent an invite again",
  "user.invite_accepted": "Set their password from an invite",
  "user.invite_failed": "Couldn't email an invite",
  "call_logs.exported": "Exported call logs",
  "reports.caller_history_viewed": "Viewed a caller's history",
  "reports.top_callers_viewed": "Viewed top and repeat callers",
  "reports.exported": "Downloaded a report",
  "reports.export_requested": "Asked for a report download",
  "reports.export_ready": "Report download ready",
  "reports.export_downloaded": "Downloaded a prepared report",
  "reports.export_failed": "Couldn't prepare a report download",
  "reports.export_expired": "A report download expired",
  "reports.template_saved": "Saved a report template",
  "reports.template_changed": "Changed a report template",
  "reports.template_shared": "Shared a report template",
  "reports.template_cloned": "Cloned a report template",
  "reports.template_deleted": "Deleted a report template",
  "reports.template_shares_removed": "Took a removed department off report templates",
  "reports.schedule_created": "Scheduled a report email",
  "reports.schedule_changed": "Changed a report email schedule",
  "reports.schedule_paused": "Paused a report email",
  "reports.schedule_resumed": "Resumed a report email",
  "reports.schedule_deleted": "Deleted a report email schedule",
  "reports.schedule_sent": "Emailed a scheduled report",
  "reports.schedule_skipped": "Skipped a scheduled report email",
  "reports.schedule_failed": "A scheduled report email failed",
  "reports.schedule_unsubscribed": "Stopped getting a report email",
  "reports.schedule_send_requested": "Asked to send a report email now",
  "tenant.report_attachment_domains_changed": "Changed the allowed email domains for report attachments",
  "call_logs.purged": "Deleted old calls (data retention)",
  "audit.views_purged": "Removed old records of who opened calls",
  "call_logs.email_sent": "Emailed a call",
  "call_logs.email_failed": "Couldn't email a call",
  "call_logs.email_not_sent": "Didn't email a call",
  "call_logs.viewed": "Opened a call",
  "call_logs.transcript_viewed": "Read a call's transcript",
  "audit.exported": "Exported the audit log",
  "call_logs.email_resent": "Sent a call summary again",
  "call_logs.shared": "Emailed a call to members",
  "live_call.transferred_to_fallback": "Sent a live call to the fallback",
  "call_logs.message_returned": "Marked a message as returned",
  "call_logs.message_unreturned": "Marked a message as waiting again",
  "settings.email_settings_updated": "Changed the email server",
  "settings.gemini_key_updated": "Changed the Gemini API key",
  "settings.help_key_updated": "Changed the Ask for help key",
  "settings.help_key_removed": "Removed the Ask for help key",
  "setup.first_admin_created": "Created the first account (first-run setup)",
  "settings.smtp_tested": "Sent a test email",
  "settings.security_policy_updated": "Changed the sign-in security policy",
  "knowledge.document_added": "Added a knowledge document",
  "knowledge.document_removed": "Removed a knowledge document",
  "knowledge.link_added": "Added a knowledge link",
  "knowledge.link_updated": "Re-read a knowledge link",
  "knowledge.link_removed": "Removed a knowledge link",
  "knowledge.note_added": "Added a knowledge note",
  "knowledge.note_edited": "Edited a knowledge note",
  "knowledge.note_removed": "Removed a knowledge note",
  "knowledge.question_dismissed": "Dismissed an unanswered question",
  "tenant.created": "Added an organisation",
  "tenant.updated": "Changed organisation settings",
  "tenant.branding_allowed": "Changed whether branding is allowed",
  "tenant.branding_updated": "Changed the organisation's branding",
  "branding.theme_changed": "Changed the organisation's theme",
  "branding.signin_changed": "Changed the organisation's sign-in page",
  "branding.font_uploaded": "Uploaded a font",
  "branding.font_removed": "Removed a font",
  "tenant.deactivated": "Deactivated an organisation",
  "meetings.started": "Started a meeting",
  "meetings.person_added": "Added someone to a meeting",
  "meetings.person_dropped": "Dropped someone from a meeting",
  "meetings.ended": "Ended a meeting",
  "meetings.notes_sent": "Sent meeting notes",
  "recording.played": "Listened to a call recording",
  "recording.downloaded": "Downloaded a call recording",
  "recording.deleted": "Deleted a call recording",
  "recording.settings_changed": "Changed the call recording settings",
  "return_calls.reconnected": "Reconnected return calls to the phone system",
  "tenant.pbx_tested": "Tested the phone system connection",
  "tenant.smtp_tested": "Sent a test email",
  "tenant.ai_notice_changed": "Changed the AI notice wording",
  "tenant.waiting_audio_changed": "Changed the waiting audio",
  "waiting_audio.uploaded": "Uploaded waiting audio",
  "waiting_audio.deleted": "Deleted waiting audio",
  "tenant.email_transcript_changed": "Changed the transcript in summary emails",
  "tenant.staff_share_mode_changed": "Changed who calls can be emailed to",
  "tenant.staff_transcripts_changed": "Changed whether staff-directory people can be sent the transcript",
  "tenant.wiring_changed": "Changed the phone system wiring",
  "tenant.history_cleared": "Cleared an organisation's history",
  "tenant.removed": "Removed an organisation",
  "membership.backfilled": "People moved to memberships",
  "tenant.owner_missing": "Organisation has no owner",
  "test_call.requested": "Placed a test call",
  "test_call.finished": "A test call ended",
  "usage.exported": "Exported usage",
  "ai_cost_rates.changed": "Changed the AI cost rates",
  "backup.run_requested": "Started a backup",
  "backup.failed": "A backup failed",
  "backup.settings_changed": "Changed the backup settings",
  "backup.location_tested": "Tested the backup location",
  "backup.folder_created": "Created the backup folder",
  "backup.copy_requested": "Copied backups to the new location",
  "backup.restore_checked": "Checked a backup to restore",
  "backup.restore_refused": "Restore refused: wrong password",
  "backup.restore_requested": "Asked for a restore",
  "backup.restore_completed": "Restored a backup",
  "backup.restore_failed": "A restore failed",
  "system.update_started": "Started an update",
  "system.update_scheduled": "Scheduled an update",
  "system.update_cancelled": "Cancelled a scheduled update",
  "system.update_succeeded": "Updated Keevah",
  "system.update_rolled_back": "An update failed; the previous version was put back",
  "system.update_failed": "An update failed",
  "system.update_missed": "A scheduled update was missed",
  "system.update_refused": "Update refused: wrong password",
  "system.update_backup_skipped": "Chose to update without a backup first",
  "system.rollback_requested": "Asked to roll back to an earlier version",
  "system.rollback_succeeded": "Rolled back to an earlier version",
  "system.rollback_failed": "A rollback failed",
  "system.rollback_refused": "Rollback refused: wrong password",
  "system.auto_rollback_changed": "Changed automatic rollback",
  "system.github_token_updated": "Saved the GitHub token for updates",
  "system.github_token_removed": "Removed the GitHub token for updates",
  "alert.test_sent": "Sent a test alert",
  "call.dialled_out": "Dialled an outside number",
  "staff.pin_set": "Set a dial-out PIN",
  "staff.pin_removed": "Removed a dial-out PIN",
  "staff.pin_failed": "Wrong dial-out PIN",
  "staff.pin_locked": "Dial-out locked (too many wrong PINs)",
  "contact.created": "Added a contact",
  "contact.updated": "Changed a contact",
  "contact.deleted": "Deleted a contact",
  "calendar.apps_updated": "Changed the calendar app settings",
  "calendar.connected": "Connected a calendar",
  "calendar.reconnected": "Reconnected a calendar",
  "calendar.disconnected": "Disconnected a calendar",
  "calendar.needs_reconnect": "A calendar stopped working and needs reconnecting",
  "calendar.connect_failed": "Couldn't connect a calendar",
  "appointments.settings_updated": "Changed the appointment settings",
  "appointment.booked": "Booked an appointment",
  "appointment.rescheduled": "Rescheduled an appointment",
  "appointment.cancelled": "Cancelled an appointment",
  "appointment.email_failed": "Couldn't email an appointment confirmation",
  // Spam and robocall blocking (issue #35).
  "call_block.added": "Blocked a number",
  "call_block.removed": "Unblocked a number",
  "call_block.auto_added": "Auto-blocked a likely spam number",
  "call_block.settings_changed": "Changed what blocked callers get",
  "call_block.platform_added": "Blocked a number for every organisation",
  "call_block.platform_removed": "Unblocked a number for every organisation",
  "webhook.created": "Added a webhook",
  "webhook.updated": "Changed a webhook",
  "webhook.deleted": "Deleted a webhook",
  "webhook.secret_rotated": "Made a new webhook signing secret",
  "webhook.disabled": "Webhook switched off after failing for a day",
  "api_token.created": "Created an API token",
  "api_token.revoked": "Revoked an API token",
  "contact.merged": "Merged two contacts",
  "contacts.purged": "Deleted callers' contacts (data retention)",
  "contacts.caller_settings_changed": "Changed returning caller settings",
  "contact.kept": "Kept or released contacts",
  "contacts.exported": "Exported contacts",
  "contacts.imported": "Imported contacts",
  "contacts.name_sounds_changed": "Changed how names are said",
  // Caller data requests (#37). Never the caller's number or name: a reference that's the same for the same caller.
  "caller_data.searched": "Searched for a caller's data",
  "caller_data.exported": "Exported a caller's data",
  "caller_data.erased": "Erased a caller's data",
  "caller_data.opt_out_added": "Stopped recording and transcribing a number",
  "caller_data.opt_out_removed": "Started recording and transcribing a number again",
};

const CALENDAR_PROVIDERS: Record<string, string> = { google: "Google", microsoft: "Microsoft 365" };
const FORMAT_NAMES: Record<string, string> = { pdf: "PDF", xlsx: "Excel", csv: "CSV" };
// Why a background download failed or expired, in plain words. Never a caller number or a template name.
const EXPORT_REASONS: Record<string, string> = {
  error: "Something went wrong while building it.",
  storage: "The file could not be stored.",
  access_changed: "Your access changed before it was built.",
  interrupted: "It was interrupted by a restart.",
  template_deleted: "The template was deleted.",
  template_refused: "The template no longer allowed it.",
  timeout: "It took too long to build.",
  crashed: "The build stopped unexpectedly.",
  retention: "The calls it covered passed the retention period.",
  time: "Kept for a day.",
  erased: "A caller's data was erased.", // only a caller erase expires with this reason; Clear history deletes them
  missing: "The file was gone.",
};
const BACKGROUND_EXPORTS = new Set(["requested", "ready", "downloaded", "failed", "expired"].map((s) => `reports.export_${s}`));

// Field names as the settings pages label them; anything else is humanised.
const FIELD_LABELS: Record<string, string> = {
  ai_persona_prompt: "Persona",
  ai_fallback_extension: "Fallback extension",
  ai_voice: "Voice",
  receptionist_name: "Receptionist name",
  time_zone: "Time zone",
  opening_hours: "Opening hours",
  retention_days: "Data retention",
  activity_view_days: "Records of who opened calls",
  noise_reduction: "Noise reduction",
  english_summaries: "English call summaries",
  ai_notice_enabled: "AI notice",
  ami_username: "AMI username",
  ami_password: "AMI password",
  pbx_host: "PBX host",
  pbx_port: "PBX port",
  department_extensions: "Departments",
  department_options: "Transfer and notes per department",
  staff_directory: "Staff",
  staff_extension_length: "Staff extension length",
  staff_strip_prefixes: "Staff caller ID prefixes",
  staff_match_caller_name: "Recognise staff by caller ID name",
  smtp_host: "SMTP host",
  smtp_port: "SMTP port",
  smtp_username: "SMTP username",
  smtp_password: "SMTP password",
  smtp_from_email: "Sender email",
  smtp_use_tls: "SMTP TLS",
  is_active: "Active",
  asterisk_trunk: "Trunk",
  asterisk_context: "Route",
  dial_out_enabled: "Staff dial-out",
  allow_live_transfer: "Send live calls to the fallback",
  outside_line_prefix: "Outside line prefix",
  return_calls_enabled: "Return calls",
  return_calls_window_hours: "Return calls look-back",
  meetings_enabled: "Meetings",
  meetings_max_people: "People per meeting",
  meetings_notes_minutes: "Longest time Keeva takes notes",
  call_recording_enabled: "Record calls",
  call_recording_keep_days: "Keep recordings for",
  call_recording_excluded_departments: "Departments that are not recorded",
  call_recording_in_backups: "Include recordings in backups",
  frustration_detection: "Notice frustrated callers",
  press_zero_enabled: "Callers can press 0 for a person",
  frustration_action: "When a caller is frustrated",
  recognise_callers: "Recognise returning callers",
  recognise_days: "Days to look back in calls",
  save_caller_contacts: "Save callers as contacts",
  country_code: "Country code for local numbers",
  extra_caps: "Extra access",
  appointments_enabled: "Appointments",
  branding_allowed: "Allow branding",
  brand_color: "Brand colour",
  theme: "Theme",
  accent_color: "Accent colour",
  sidebar_color: "Sidebar colour",
  font: "Typeface",
  email_footer: "Email footer",
  signin_welcome: "Welcome line",
  logo_light: "Light logo",
  logo_dark: "Dark logo",
  can_read_transcripts: "Can read transcripts",
  can_export: "Can export call logs",
};
// The extra access a person can be given, as the Members page words it.
const EXTRA_ACCESS: Record<string, string> = {
  "contacts.view": "View contacts",
  "contacts.edit": "Add and edit contacts",
  "contacts.delete": "Merge and delete contacts",
  "appointments.view": "View appointments",
  "appointments.manage": "Manage appointments",
  "branding.manage": "Manage branding",
  "settings.staff": "Manage staff directory",
  "settings.sharing": "Manage who calls can be emailed to",
  "guide.view": "About Keevah",
  "guide.ask": "Ask for help",
  "calls.meetings": "Start meetings",
  "calls.meetings_outside": "Add outside numbers to meetings",
  "calls.resend_email": "Email and share calls",
};
// Notice frustrated callers: what the receptionist does then.
const FRUSTRATION_ACTIONS: Record<string, string> = {
  offer: "offer to put them through",
  transfer: "put them through automatically",
};
const fieldLabel = (field: string) => FIELD_LABELS[field] ?? humanize(field);

const FAILURE_REASONS: Record<string, string> = {
  unknown_account: "No account with this email",
  wrong_password: "Wrong password",
  inactive_account: "Account is deactivated",
  inactive_organisation: "Organisation is deactivated", // before memberships; kept for older events
  no_organisation: "Not a member of any active organisation",
};

// Why an emailed code (password reset, email change) was refused.
const CODE_REASONS: Record<string, string> = {
  invalid: "Wrong code",
  expired: "Code expired",
  locked: "Too many wrong codes",
};

// How a test call ended (test_call.finished's outcome), in the Setup card's words.
const TEST_CALL_OUTCOMES: Record<string, string> = {
  finished: "Finished",
  no_answer: "No answer",
  failed: "Couldn't place the call",
};

const SECOND_STEP_METHODS: Record<string, string> = {
  totp: "Authenticator app code",
  recovery_code: "Recovery code",
};

export const OUTCOMES: Record<AuditOutcome, { label: string; tone: Tone }> = {
  success: { label: "Done", tone: "success" },
  failure: { label: "Failed", tone: "danger" },
  denied: { label: "Blocked", tone: "warning" },
  skipped: { label: "Not sent", tone: "warning" },
};

export function eventLabel(action: string): string {
  return LABELS[action] ?? humanize(action.replace(".", " "));
}

function showField(field: string, value: unknown): string {
  if (field === "activity_view_days") return typeof value === "number" ? `${value} days` : "kept";
  if (field === "retention_days") return typeof value === "number" ? `${value} days` : "kept forever";
  if ((field === "dial_out_enabled" || field === "return_calls_enabled" || field === "meetings_enabled" || field === "call_recording_enabled" || field === "call_recording_in_backups" || field === "allow_live_transfer" || field === "staff_match_caller_name") && typeof value === "boolean") {
    return value ? "on" : "off";
  }
  if (field === "call_recording_keep_days") return typeof value === "number" ? `${value} days` : "until deleted";
  if (field === "return_calls_window_hours" && typeof value === "number") return `${value} hours`;
  if ((field === "appointments_enabled" || field === "branding_allowed") && typeof value === "boolean") return value ? "on" : "off";
  if (field === "extra_caps" && Array.isArray(value)) return value.length ? value.map((c) => EXTRA_ACCESS[String(c)] ?? humanize(String(c))).join(", ") : "none";
  if (field === "staff_strip_prefixes" && Array.isArray(value)) return value.length ? value.join(", ") : "none";
  if (field === "staff_extension_length" && value === null) return "none";
  if (field === "outside_line_prefix" && value === "") return "none";
  if ((field === "frustration_detection" || field === "press_zero_enabled") && typeof value === "boolean") return value ? "on" : "off";
  if (field === "frustration_action" && typeof value === "string") return FRUSTRATION_ACTIONS[value] ?? value;
  return show(value);
}

/** A branding value as the Branding page names it: a theme or typeface by its label, a colour as it is. */
function brandingValue(field: string, value: unknown): string {
  if (value === null || value === undefined) return "none";
  const key = String(value);
  if (field === "theme" && Object.hasOwn(THEMES, key)) return THEMES[key as keyof typeof THEMES].label;
  if (field === "font") return typefaceLabel(key);
  return key;
}

function show(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "object" && !Array.isArray(value)) {
    const entries = Object.entries(value as Record<string, unknown>);
    return entries.length ? entries.map(([k, v]) => `${k} ${String(v)}`).join(", ") : "none";
  }
  return String(value);
}

// Why a scheduled report email skipped someone or failed, about the person it was for.
const SCHEDULE_REASONS: Record<string, string> = {
  inactive: "The person is no longer an active member",
  no_access: "The person can't use this organisation any more",
  no_reports_view: "The person can't see reports",
  template_not_shared: "The person can't open the template",
  erased_during_build: "Caller data was erased while the report was being made",
  send_failed: "The email couldn't be sent",
  organisation_off: "The organisation is switched off",
  no_server: "No email server is set up",
  no_tls: "The email server doesn't use TLS",
  interrupted: "Keevah restarted while it was sending",
  no_calls_view: "Can't view call logs",
  preparing: "Caller numbers were still being prepared",
};
const DOWNGRADES: Record<string, string> = {
  no_export: "no Download reports",
  domain: "address not at an allowed domain",
  too_large: "file over 10 MB",
};
const listOrNone = (value: unknown) => (Array.isArray(value) && value.length ? value.join(", ") : "none");

/** Scheduled report emails. Ids and counts only: a recipient is a membership number, never an address or a template name. */
function scheduleSummary(event: AuditEvent): string | null {
  const d = event.details;
  if (event.action === "tenant.report_attachment_domains_changed") return `From ${listOrNone(d.before)} to ${listOrNone(d.after)}`;
  if (event.action === "reports.schedule_sent") {
    const how = d.delivery === "attachment" ? (typeof d.format === "string" ? (FORMAT_TEXT[d.format as keyof typeof FORMAT_TEXT] ?? d.format.toUpperCase()) : "an attachment") : "a link";
    const to = typeof d.recipient === "number" ? `a member (#${d.recipient})` : "a member";
    const rows = typeof d.rows === "number" ? `, ${d.rows.toLocaleString()} ${d.rows === 1 ? "row" : "rows"}` : "";
    const why = typeof d.downgraded === "string" ? `, a link instead (${DOWNGRADES[d.downgraded] ?? humanize(d.downgraded).toLowerCase()})` : "";
    return `To ${to} as ${how}${rows}${why}`;
  }
  if (event.action === "reports.schedule_paused" || event.action === "reports.schedule_skipped" || event.action === "reports.schedule_failed") {
    if (typeof d.reason !== "string") return null;
    const words = event.action === "reports.schedule_paused" ? PAUSE_AUDIT_TEXT : { ...PAUSE_AUDIT_TEXT, ...SCHEDULE_REASONS };
    return (words as Record<string, string>)[d.reason] ?? humanize(d.reason);
  }
  return null;
}

const DELIVERY_KINDS: Record<string, string> = {
  summary: "Summary",
  resend: "Summary sent again",
  share: "Shared",
  transfer_notes: "Call notes",
  return_call: "Return-call message",
  meeting_notes: "Meeting notes",
};

/** Who a delivery was meant for, in words. A line without an intended recipient is still readable. */
function intendedWords(intended: unknown, kind: string): string {
  const who = intended && typeof intended === "object" ? (intended as { type?: string; name?: string }) : null;
  if (!who || typeof who.type !== "string") return "Unknown recipient";
  if (who.type === "org") return kind === "summary" || kind === "resend" ? "your organisation's address" : "your organisation";
  if (typeof who.name !== "string" || !who.name) return "Unknown recipient";
  return who.type === "department" ? departmentLabel(who.name) : who.name;
}

/** An email about a call, one line per recipient: "Call notes to Sales", "Shared with Sara Ali", then why it didn't go. */
function deliverySummary(event: AuditEvent): string | null {
  if (!/^call_logs\.email_(sent|failed|not_sent)$/.test(event.action)) return null;
  const d = event.details;
  if (typeof d.kind !== "string") return null;
  const kind = DELIVERY_KINDS[d.kind] ?? humanize(d.kind);
  const line = `${kind} ${d.kind === "share" ? "with" : "to"} ${intendedWords(d.intended, d.kind)}`;
  return typeof d.reason === "string" && d.reason ? `${line}. ${deliveryReason(d.reason)}` : line;
}

/** One line of context: what changed, why it failed, how much was exported. */
export function eventSummary(event: AuditEvent): string {
  const d = event.details;
  const scheduled = scheduleSummary(event);
  if (scheduled !== null) return scheduled;
  if (event.action === "meetings.person_dropped" && d.left === true) return "Left the meeting";
  if (event.action === "auth.login_failed" && typeof d.reason === "string") return FAILURE_REASONS[d.reason] ?? humanize(d.reason);
  if (event.action === "call_logs.exported" && typeof d.rows === "number") {
    const filters = Object.keys((d.filters as Record<string, unknown>) ?? {});
    return `${d.rows.toLocaleString()} ${d.rows === 1 ? "row" : "rows"}${filters.length ? `, filtered by ${filters.map(humanize).join(", ").toLowerCase()}` : ""}`;
  }
  if ((event.action === "reports.exported" || BACKGROUND_EXPORTS.has(event.action)) && typeof d.report === "string" && typeof d.format === "string") {
    // A report added later falls back to its key.
    const title = reportTitle(d.report) ?? humanize(d.report);
    const format = FORMAT_NAMES[d.format] ?? d.format.toUpperCase();
    // Only the report, format, row count and a plain reason: the filters and the template are left out.
    const rows = typeof d.rows === "number" ? `, ${d.rows.toLocaleString()} ${d.rows === 1 ? "row" : "rows"}` : "";
    const why = typeof d.reason === "string" ? EXPORT_REASONS[d.reason] : undefined;
    return `${title} as ${format}${rows}${why ? `. ${why}` : ""}`;
  }
  // Caller history names the caller by reference only, never the number, as caller data requests do.
  if (event.action === "reports.caller_history_viewed") {
    return typeof d.caller_ref === "string" ? `Caller ${d.caller_ref.slice(0, 8)}` : "";
  }
  if (event.action === "reports.top_callers_viewed" && typeof d.rows === "number") {
    return `${d.rows.toLocaleString()} ${d.rows === 1 ? "caller" : "callers"}`;
  }
  if (event.action === "reports.template_shared") {
    const roles = Array.isArray(d.roles) ? d.roles.length : 0;
    const departments = Array.isArray(d.departments) ? d.departments.length : 0;
    const parts = [roles ? `${roles} ${roles === 1 ? "role" : "roles"}` : null,
      departments ? `${departments} ${departments === 1 ? "department" : "departments"}` : null].filter(Boolean);
    return parts.length ? `With ${parts.join(" and ")}` : "Private";
  }
  if (event.action === "reports.template_shares_removed" && Array.isArray(d.departments)) {
    const shares = typeof d.shares === "number" ? `, ${d.shares} ${d.shares === 1 ? "share" : "shares"}` : "";
    return `${d.departments.map((key) => humanize(String(key))).join(", ")}${shares}`;
  }
  if (event.action.startsWith("reports.template_") && typeof d.report === "string") {
    const title = reportTitle(d.report) ?? humanize(d.report);
    const withOwner = event.action === "reports.template_deleted" && (d.why === "owner_removed" || d.why === "owner_deleted");
    return withOwner ? `${title}, with its owner` : title;
  }
  if (event.action === "auth.sessions_revoked" && typeof d.ended === "number") return `${d.ended} signed out`;
  const delivery = deliverySummary(event);
  if (delivery !== null) return delivery;
  if (event.action === "call_logs.email_failed" && typeof d.reason === "string") {
    return typeof d.to === "string" ? `To ${d.to}: ${d.reason}` : d.reason;
  }
  if (event.action === "call_logs.email_resent" && typeof d.to === "string") return `To ${d.to}`;
  if (event.action === "live_call.transferred_to_fallback" && typeof d.extension === "string") {
    const results: Record<string, string> = { put_through: "answered", no_answer: "nobody answered" };
    const result = typeof d.result === "string" ? (results[d.result] ?? humanize(d.result).toLowerCase()) : null;
    return [`Extension ${d.extension}`, result].filter(Boolean).join(": ");
  }
  if (event.action === "call_logs.shared" && Array.isArray(d.to)) {
    const parts = Array.isArray(d.parts) ? `: ${d.parts.join(", ")}` : "";
    return `To ${d.to.join(", ")}${parts}`;
  }
  if (event.action === "call_logs.purged" && typeof d.deleted === "number") {
    return `${d.deleted.toLocaleString()} ${d.deleted === 1 ? "call" : "calls"} older than ${d.retention_days} days`;
  }
  if (event.action === "auth.two_step_failed") {
    const method = typeof d.method === "string" ? (SECOND_STEP_METHODS[d.method] ?? humanize(d.method)) : null;
    return [method, typeof d.device === "string" ? d.device : null].filter(Boolean).join(" · ");
  }
  if (event.action === "auth.recovery_code_used" && typeof d.codes_left === "number") {
    if (d.codes_left === 0) return "No recovery codes left";
    return `${d.codes_left} recovery ${d.codes_left === 1 ? "code" : "codes"} left`;
  }
  if (event.action === "auth.session_revoked" && typeof d.device === "string") return d.device;
  if (event.action === "auth.email_change_requested" && typeof d.to === "string") return `New address: ${d.to}`;
  if (event.action === "auth.email_changed" && typeof d.from === "string" && typeof d.to === "string") {
    return `${d.from} → ${d.to}`;
  }
  if (event.action === "auth.password_reset_failed" || event.action === "auth.email_change_failed") {
    // No reason means the current password was wrong (an email change asks for it first).
    if (typeof d.reason === "string") return CODE_REASONS[d.reason] ?? humanize(d.reason);
    if (event.action === "auth.email_change_failed") return "Wrong password";
  }
  if (event.action === "auth.two_step_change_failed") return "Wrong password";
  // The wording itself, not a before/after diff (which would go character by character).
  if (event.action === "tenant.ai_notice_changed") {
    return typeof d.after === "string" && d.after ? `“${d.after}”` : "Back to the standard wording";
  }
  if (event.action === "tenant.waiting_audio_changed" && d.after && typeof d.after === "object") {
    const after = d.after as { default?: string; messages?: number; departments?: Record<string, string> };
    const own = Object.keys(after.departments ?? {}).length;
    return [
      `Now: ${waitingChoice(after.default)}`,
      after.messages ? `${after.messages} ${after.messages === 1 ? "message" : "messages"}` : null,
      own ? `${own} ${own === 1 ? "department has" : "departments have"} their own` : null,
    ].filter(Boolean).join(" · ");
  }
  if (event.action.startsWith("waiting_audio.") && typeof d.name === "string") {
    const kind = d.kind === "message" ? "a message" : d.kind === "music" ? "music" : null;
    return [d.name, kind].filter(Boolean).join(" · ");
  }
  // Who calls can be emailed to now, then what it was.
  if (event.action === "tenant.staff_share_mode_changed" && typeof d.to === "string") {
    return typeof d.from === "string" ? `${staffShareModeLabel(d.to)} · before: ${staffShareModeLabel(d.from)}` : staffShareModeLabel(d.to);
  }
  if (event.action === "tenant.staff_transcripts_changed" && typeof d.include === "boolean") {
    return d.include ? "On" : "Off";
  }
  if (event.action === "tenant.email_transcript_changed" && typeof d.include === "boolean") {
    return d.include ? "Transcript included" : "Transcript left out";
  }
  if (event.action === "test_call.finished" && typeof d.target === "string") {
    // Events recorded before the outcome was carry the number alone.
    const outcome = typeof d.outcome === "string" ? (TEST_CALL_OUTCOMES[d.outcome] ?? humanize(d.outcome)) : null;
    const reason = typeof d.detail === "string" && outcome ? d.detail : null;
    return [`To ${d.target}`, outcome, reason].filter(Boolean).join(" · ");
  }
  if (event.action.startsWith("test_call.") && typeof d.target === "string") {
    return d.plays === "waiting_audio" ? `To ${d.target} · the waiting audio` : `To ${d.target}`;
  }
  if ((event.action === "backup.failed" || event.action === "backup.restore_failed" || event.action === "backup.location_tested") &&
      typeof d.detail === "string") return d.detail;
  if (event.action === "backup.folder_created" && typeof d.path === "string") return d.path;
  if ((event.action === "backup.restore_requested" || event.action === "backup.restore_checked") && typeof d.created_at === "string") {
    return `The backup from ${formatDateTimeWithZone(d.created_at)}${d.same_server === false ? " · from another server" : ""}`;
  }
  if (event.action === "system.auto_rollback_changed" && typeof d.enabled === "boolean") return d.enabled ? "Turned on" : "Turned off";
  if (event.action.startsWith("system.rollback_") && typeof d.from === "string" && typeof d.to === "string") {
    const versions = `${d.from} → ${d.to}`;
    if (d.data === "restore") return `${versions} · restoring the backup taken before the update`;
    if (d.data === "keep") return `${versions} · keeping today's data`;
    return typeof d.detail === "string" && event.action === "system.rollback_failed" ? `${versions} · ${d.detail}` : versions;
  }
  if (event.action.startsWith("system.update_") && typeof d.from === "string" && typeof d.to === "string") {
    const versions = `${d.from} → ${d.to}`;
    // A missed or scheduled one says when; a failed one says why.
    if (typeof d.at === "string" && event.action !== "system.update_started") return `${versions} · for ${formatDateTimeWithZone(d.at)}`;
    return typeof d.detail === "string" && event.action !== "system.update_succeeded" ? `${versions} · ${d.detail}` : versions;
  }
  if (event.action === "tenant.removed" && typeof d.name === "string") return d.name;
  // Dial-out: who and which number. A PIN event names the person only: its digits are never recorded, nor shown.
  if (event.action === "call.dialled_out") {
    const person = typeof d.person === "string" && d.person ? d.person : null;
    const number = typeof d.number === "string" ? formatUaeNational(d.number) : "";
    const what = typeof d.contact === "string" && d.contact ? `${d.contact} (${number})` : number;
    return person ? `${person} dialled ${what}` : what;
  }
  if (event.action.startsWith("staff.pin_")) {
    const person = typeof d.person === "string" ? d.person : "";
    return event.action === "staff.pin_locked" && person ? `${person} can't dial out for an hour` : person;
  }
  if (event.action.startsWith("call_block.") && typeof d.number === "string") {
    // "+44 7700 900123 · allow list", "+234 (prefix)"; an allow-list entry says so, a block is what's expected.
    const what = `${d.number}${d.kind === "prefix" ? " (prefix)" : ""}${d.list === "allow" ? " · allow list" : ""}`;
    return event.action === "call_block.auto_added" ? `${what} · likely spam` : what;
  }
  // Webhooks and API tokens (#40): which one. Never a secret or a token: the backend doesn't record them.
  if (event.action.startsWith("webhook.") && typeof d.webhook === "string") {
    if (typeof d.reason === "string") return `${d.webhook} · ${d.reason}`;
    const changed = d.changes && typeof d.changes === "object" ? Object.keys(d.changes as object) : [];
    const words: Record<string, string> = { site: "address", description: "name", events: "events", transcript: "transcript", on: "on or off" };
    return changed.length ? `${d.webhook} · changed ${changed.map((k) => words[k] ?? humanize(k)).join(", ")}` : d.webhook;
  }
  if (event.action.startsWith("api_token.") && typeof d.name === "string") {
    return typeof d.prefix === "string" ? `${d.name} (${d.prefix}…)` : d.name;
  }
  if (event.action === "contact.merged" && typeof d.name === "string" && typeof d.merged === "string") {
    return `${d.merged} merged into ${d.name}`;
  }
  if (event.action === "contacts.purged" && typeof d.deleted === "number") {
    return `${d.deleted.toLocaleString()} ${d.deleted === 1 ? "caller" : "callers"} who hadn't called in ${d.retention_days} days`;
  }
  if (event.action.startsWith("contact.") && typeof d.name === "string") {
    return typeof d.number === "string" ? `${d.name} · ${formatUaeNational(d.number)}` : d.name;
  }
  if (event.action.startsWith("caller_data.")) return describeCallerData(d);
  // A calendar: which one, from which service, signed in as whom (and why it failed, when it did).
  if (event.action.startsWith("calendar.") && event.action !== "calendar.apps_updated") {
    const provider = typeof d.provider === "string" ? (CALENDAR_PROVIDERS[d.provider] ?? humanize(d.provider)) : null;
    const label = typeof d.label === "string" && d.label ? d.label : null;
    const account = typeof d.account === "string" && d.account ? d.account : null;
    const reason = typeof d.detail === "string" ? d.detail : typeof d.reason === "string" ? d.reason : null;
    const line = [label, provider, account].filter(Boolean).join(" · ");
    if (line || reason) return [line, reason].filter(Boolean).join(": ");
  }
  // An appointment: what, when (in the organisation's zone), and for whom.
  if (event.action.startsWith("appointment.")) {
    const type = typeof d.type === "string" && d.type ? d.type : null;
    const start = typeof d.start === "string" && d.start ? formatDateTimeWithZone(d.start) : null;
    const caller = typeof d.caller_name === "string" && d.caller_name ? `for ${d.caller_name}` : null;
    const line = [type, start, caller].filter(Boolean).join(" · ");
    if (line) return line;
  }
  // A font file: which weight, the file's name, what it replaced, and the typeface going back to Fira Sans when the
  // last file went.
  if ((event.action === "branding.font_uploaded" || event.action === "branding.font_removed") && typeof d.slot === "string") {
    const replaced = Array.isArray(d.replaced) && d.replaced.length ? `replaced ${d.replaced.map((s) => slotLabel(String(s))).join(", ")}` : null;
    const reset = Array.isArray(d.font) ? `${fieldLabel("font")}: ${brandingValue("font", d.font[0])} → ${brandingValue("font", d.font[1])}` : null;
    const file = typeof d.filename === "string" && d.filename ? d.filename : null;
    return [slotLabel(d.slot), file, replaced, reset].filter(Boolean).join(" · ");
  }
  if ((event.action === "tenant.branding_updated" || event.action === "branding.theme_changed" || event.action === "branding.signin_changed") && d.changes && typeof d.changes === "object") {
    // A logo says "changed" or "removed"; the colour and footer carry before and after.
    return Object.entries(d.changes as Record<string, unknown>).map(([field, v]) => Array.isArray(v)
      ? `${fieldLabel(field)}: ${brandingValue(field, v[0])} → ${brandingValue(field, v[1])}` : `${fieldLabel(field)} ${String(v)}`).join(" · ");
  }
  const changes = d.changes as Record<string, [unknown, unknown]> | undefined;
  const edited = Array.isArray(d.edited) ? (d.edited as string[]) : [];
  const credentials = Array.isArray(d.credentials_updated) ? (d.credentials_updated as string[]) : [];
  if ((changes && typeof changes === "object") || edited.length || credentials.length) {
    return [
      ...Object.entries(changes ?? {}).map(([field, [before, after]]) => `${fieldLabel(field)}: ${showField(field, before)} → ${showField(field, after)}`),
      ...edited.map((field) => `${fieldLabel(field)} edited`),
      ...credentials.map((field) => `New ${fieldLabel(field)}`),
    ].join("; ");
  }
  if (event.action.endsWith("_tested") && typeof d.detail === "string") return d.detail;
  const before = d.before as Record<string, unknown> | undefined;
  const after = d.after as Record<string, unknown> | undefined;
  if (before && after) {
    return Object.keys(after)
      .filter((k) => before[k] !== after[k])
      .map((k) => `${humanize(k)}: ${show(before[k])} → ${show(after[k])}`)
      .join("; ");
  }
  if (typeof d.email === "string") return d.email;
  return "";
}

/** A waiting audio choice as the audit line keeps it ("tone", "music:calm-piano", "upload:3"), in words. */
function waitingChoice(value: string | undefined): string {
  if (!value || value === "tone") return "the hold tone";
  if (value === "silence") return "silence";
  if (value.startsWith("music:")) return humanize(value.slice("music:".length).replace(/-/g, " "));
  return "an upload";
}

const CALLER_DATA_WORDS: Record<string, [string, string]> = {
  calls: ["call", "calls"],
  contacts: ["contact", "contacts"],
  webhook_deliveries: ["webhook delivery", "webhook deliveries"],
  unsaved_calls: ["unsaved call", "unsaved calls"],
  audit_lines: ["audit line blanked", "audit lines blanked"],
  report_templates: ["report template", "report templates"],
  report_downloads: ["report download", "report downloads"],
};

/** Caller data requests (#37): which caller (a reference, never the number), and how much was found or erased. */
function describeCallerData(d: Record<string, unknown>): string {
  if (d.by === "name") {
    const n = (d.found as { numbers?: number } | undefined)?.numbers ?? 0;
    return `By name · ${n} ${n === 1 ? "number" : "numbers"} found`;
  }
  const ref = typeof d.caller_ref === "string" ? `Caller ${d.caller_ref.slice(0, 8)}` : "";
  const counts = (d.erased ?? d.exported ?? d.found) as Record<string, number> | undefined;
  const parts = Object.entries(counts ?? {}).flatMap(([key, n]) => {
    const words = CALLER_DATA_WORDS[key];
    return words && typeof n === "number" && n > 0 ? [`${n} ${words[n === 1 ? 0 : 1]}`] : [];
  });
  const verb = d.erased ? "erased " : "";
  return [ref, parts.length ? verb + parts.join(", ") : null].filter(Boolean).join(" · ");
}
