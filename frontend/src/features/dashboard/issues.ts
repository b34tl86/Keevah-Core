import type { BoardRow } from "@/features/board/api";
import { pluralize } from "@/lib/format";
import type { StatusItem } from "./api";

interface Issue {
  key: string;
  severity: "danger" | "warning";
  title: string;
  detail: string;
  to: string;
  action: string;
}

export type CheckLike = Pick<StatusItem, "name" | "label" | "status"> & { detail: string | null };

/**
 * The telephony check when it is failing, so calls aren't being answered (callers go to the fallback
 * extension); undefined while it answers. The pill, the alert strip and the server status panel all ask this.
 */
export function failingTelephony<T extends CheckLike>(checks: T[]): T | undefined {
  return checks.find((c) => c.name === "telephony" && c.status === "error");
}

/** True when telephony is off on purpose (the Mac and Windows packages): not a fault, but no live calls either. */
export const telephonyOff = (checks: CheckLike[]) =>
  checks.some((c) => c.name === "telephony" && c.status === "not_configured");

/** How many checks need a look: warnings and failures. */
export const checksToLookAt = (checks: CheckLike[]) =>
  checks.filter((c) => c.status === "warning" || c.status === "error").length;

/** What needs fixing, failures first, each with a link to fix it. AI and email problems are listed per organisation. */
export function issuesFrom(rows: BoardRow[], checks: CheckLike[] = []): Issue[] {
  const issues: Issue[] = [];
  for (const c of checks) {
    if (c.status === "error" || (c.status === "warning" && !["ai_problems", "email"].includes(c.name))) {
      issues.push({ key: `check-${c.name}`, severity: c.status === "error" ? "danger" : "warning", title: c.label,
                    detail: c.detail ?? c.label, to: "/system", action: "Open System health" });
    }
  }
  for (const r of rows) {
    if (r.failed_emails_24h) {
      issues.push({
        key: `email-${r.id}`, severity: "danger", title: r.name,
        detail: `${pluralize(r.failed_emails_24h, "call summary", "call summaries")} couldn't be emailed in the last 24 hours`,
        to: `/settings/email-summaries?tenant_id=${r.id}#notifications`, action: "Check email notifications",
      });
    }
    if (r.ai_problems_24h) {
      issues.push({
        key: `ai-${r.id}`, severity: "warning", title: r.name,
        detail: `${pluralize(r.ai_problems_24h, "call")} couldn't reach the AI or lost it in the last 24 hours`,
        to: `/call-logs?tenant_id=${r.id}`, action: "See its calls",
      });
    }
  }
  return issues.sort((a, b) => (a.severity === b.severity ? 0 : a.severity === "danger" ? -1 : 1));
}
