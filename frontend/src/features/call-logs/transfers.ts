// A call's transfer attempts in a few plain words, for the call's sheet and its row in the list.
import { formatTime, humanize } from "@/lib/format";
import { formatUaeNational } from "@/lib/phone";
import type { CallLog, TransferAttempt } from "@/types/api";

/**
 * One attempt: "Put through to Support · warm · accepted", "Sales didn't take it", "Support no answer". A person asked
 * for by name reads "John Smith (Support)", or "John Smith" with no department. Without the style, for the list, where
 * the Transferred to column already says "(warm)".
 */
export function describeAttempt(attempt: TransferAttempt, { style = true }: { style?: boolean } = {}): string {
  if (attempt.dialled) return describeDialOut(attempt);
  if (attempt.style === "takeover") return describeTakeover(attempt);
  const who = whoFor(attempt);
  // A style newer than this page is left out rather than printed raw.
  const known = attempt.style === "cold" || attempt.style === "warm";
  const through = style && known ? `Put through to ${who} · ${attempt.style}` : `Put through to ${who}`;
  switch (attempt.outcome) {
    case "put_through":
      return through;
    case "accepted":
      return `${through} · accepted`;
    // Also a caller who hung up while the colleague was being asked, so it says what happened, not who chose it.
    case "declined":
      return `${who} didn't take it`;
    case "no_answer":
      return `${who} no answer`;
    default:
      // No outcome at all: just who it was.
      if (!attempt.outcome) return who;
      // An outcome newer than this page, in its own words.
      return `${who} ${humanize(String(attempt.outcome)).toLowerCase()}`;
  }
}

/**
 * A member of staff had Keevah dial out: "Dialled Ahmed at Emaar (050 123 4567) for John Smith", "Dialled 050 123 4567
 * for John Smith", or without " for …" when no one is named. The number as it's dialled in the UAE.
 */
function describeDialOut({ dialled, contact, person }: TransferAttempt): string {
  const number = formatUaeNational(dialled);
  const what = contact ? `${contact} (${number})` : number;
  return person ? `Dialled ${what} for ${person}` : `Dialled ${what}`;
}

/**
 * Someone on the dashboard moved the call: "Sent to the fallback by Sam Lee", "Taken by Sam Lee (Receptionist) at 10:42"
 * (the role is part of `by` when the person took it to their own phone), or, when nobody answered, "Sam Lee tried to
 * send it to the fallback · no answer".
 */
function describeTakeover({ by, reason, outcome, at }: TransferAttempt): string {
  const who = by || "A colleague";
  const when = at ? ` at ${formatTime(at)}` : "";
  if (reason === "sent") {
    return outcome === "put_through" ? `Sent on by ${who}${when}` : `${who} tried to send it on · no answer`;
  }
  const fallback = reason !== "taken";
  if (outcome === "put_through") return fallback ? `Sent to the fallback by ${who}${when}` : `Taken by ${who}${when}`;
  return fallback ? `${who} tried to send it to the fallback · no answer` : `${who} tried to take it · no answer`;
}

/** Who an attempt rang: the person as named, with their department, or the department alone. */
function whoFor({ person, department }: TransferAttempt): string {
  if (!person) return humanize(department);
  return department ? `${person} (${humanize(department)})` : person;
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
