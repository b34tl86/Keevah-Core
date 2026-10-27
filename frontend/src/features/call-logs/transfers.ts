// A call's transfer attempts in a few plain words, for the call's sheet and its row in the list.
import { humanize } from "@/lib/format";
import type { CallLog, TransferAttempt } from "@/types/api";

/**
 * One attempt: "Put through to Support · warm · accepted", "Sales didn't take it", "Support no answer". Without the
 * style, for the list, where the Transferred to column already says "(warm)".
 */
export function describeAttempt(attempt: TransferAttempt, { style = true }: { style?: boolean } = {}): string {
  const department = humanize(attempt.department);
  // A style newer than this page is left out rather than printed raw.
  const known = attempt.style === "cold" || attempt.style === "warm";
  const through = style && known ? `Put through to ${department} · ${attempt.style}` : `Put through to ${department}`;
  switch (attempt.outcome) {
    case "put_through":
      return through;
    case "accepted":
      return `${through} · accepted`;
    // Also a caller who hung up while the colleague was being asked, so it says what happened, not who chose it.
    case "declined":
      return `${department} didn't take it`;
    case "no_answer":
      return `${department} no answer`;
    default:
      // No outcome at all: just who it was.
      if (!attempt.outcome) return department;
      // An outcome newer than this page, in its own words.
      return `${department} ${humanize(String(attempt.outcome)).toLowerCase()}`;
  }
}

/** Every attempt in order, then "message taken" when the caller left one: null for a call with none recorded. */
export function transferLine(call: Pick<CallLog, "transfer_attempts" | "disposition">): string | null {
  if (!call.transfer_attempts.length) return null;
  const parts = call.transfer_attempts.map((attempt) => describeAttempt(attempt));
  if (call.disposition === "voicemail") parts.push("message taken");
  return parts.join(" · ");
}

/** How the last attempt went, for the list's outcome cell; null for a call with none recorded. */
export function lastTransferOutcome(call: Pick<CallLog, "transfer_attempts">): string | null {
  const last = call.transfer_attempts.at(-1);
  return last ? describeAttempt(last, { style: false }) : null;
}
