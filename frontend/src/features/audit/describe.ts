// Plain-language wording for audit events. Unknown actions fall back to a readable form of their
// name, so events added later (for example organisation changes) still display sensibly.
import { humanize } from "@/lib/format";
import type { AuditEvent, AuditOutcome } from "./api";
import type { Tone } from "@/lib/status";

const LABELS: Record<string, string> = {
  "auth.login": "Signed in",
  "auth.login_failed": "Sign-in failed",
  "auth.login_blocked": "Sign-in blocked (account locked)",
  "auth.logout": "Signed out",
  "auth.password_changed": "Changed their password",
  "auth.password_change_failed": "Password change failed",
  "auth.sessions_revoked": "Signed out their other devices",
  "user.created": "Added a user",
  "user.updated": "Changed a user",
  "user.password_reset": "Reset a user's password",
  "user.deactivated": "Deactivated a user",
  "user.reactivated": "Reactivated a user",
  "call_logs.exported": "Exported call logs",
  "settings.security_policy_updated": "Changed the sign-in security policy",
};

const FAILURE_REASONS: Record<string, string> = {
  unknown_account: "No account with this email",
  wrong_password: "Wrong password",
  inactive_account: "Account is deactivated",
  inactive_organisation: "Organisation is deactivated",
};

export const OUTCOMES: Record<AuditOutcome, { label: string; tone: Tone }> = {
  success: { label: "Success", tone: "success" },
  failure: { label: "Failed", tone: "danger" },
  denied: { label: "Blocked", tone: "warning" },
};

export function eventLabel(action: string): string {
  return LABELS[action] ?? humanize(action.replace(".", " "));
}

const show = (value: unknown) => (value === null || value === undefined || value === "" ? "—" : String(value));

/** One line of context: what changed, why it failed, how much was exported. */
export function eventSummary(event: AuditEvent): string {
  const d = event.details;
  if (event.action === "auth.login_failed" && typeof d.reason === "string") return FAILURE_REASONS[d.reason] ?? humanize(d.reason);
  if (event.action === "call_logs.exported" && typeof d.rows === "number") {
    const filters = Object.keys((d.filters as Record<string, unknown>) ?? {});
    return `${d.rows.toLocaleString()} ${d.rows === 1 ? "row" : "rows"}${filters.length ? `, filtered by ${filters.map(humanize).join(", ").toLowerCase()}` : ""}`;
  }
  if (event.action === "auth.sessions_revoked" && typeof d.ended === "number") return `${d.ended} signed out`;
  const changes = d.changes as Record<string, [unknown, unknown]> | undefined;
  if (changes && typeof changes === "object") {
    return Object.entries(changes)
      .map(([field, [before, after]]) => `${humanize(field)}: ${show(before)} → ${show(after)}`)
      .join("; ");
  }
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
