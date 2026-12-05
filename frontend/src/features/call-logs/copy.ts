// Words the call pages share.
import { humanize } from "@/lib/format";
import type { ReturnCall } from "@/types/api";

const RETURN_OUTCOMES = { put_through: "put through", message: "message taken", declined: "caller said no" } as const;

/** What the call page says about a caller returning a colleague's missed call. */
export function returnCallLine(rc: ReturnCall): string {
  const line = `Returning a call from ext ${rc.extension}`;
  return rc.outcome ? `${line} · ${RETURN_OUTCOMES[rc.outcome]}` : line;
}

export const TRANSCRIPT_HIDDEN = "Transcripts are hidden for you. Ask an admin if you need them.";

/** "billing_team" -> "Billing team", joined with commas and "and". */
function listOf(names: string[]): string {
  const words = names.map((n) => humanize(n));
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

/** What a department-limited person sees, said once on the call logs page. */
export function departmentsLine(departments: string[]): string {
  return `You see calls for ${listOf(departments)} only. Calls with no department aren't shown.`;
}
