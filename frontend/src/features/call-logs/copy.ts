// Words the call pages share.
import { formatTime, humanize, parseUtc } from "@/lib/format";
import type { MeetingPerson, MeetingRecord, ReturnCall } from "@/types/api";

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

const PERSON_KINDS: Record<MeetingPerson["kind"], string> = {
  caller: "Caller",
  staff: "Colleague",
  department: "Department",
  outside: "Outside number",
  keeva: "Keeva",
};
export const meetingPersonKind = (person: MeetingPerson) => PERSON_KINDS[person.kind] ?? humanize(person.kind);

/** "16 min", or "under a minute", from two moments; whole minutes. */
function stayed(from: string, to: string): string | null {
  const start = parseUtc(from);
  const end = parseUtc(to);
  if (!start || !end) return null;
  const seconds = Math.max(0, (end.getTime() - start.getTime()) / 1000);
  return seconds < 60 ? "under a minute" : `${Math.round(seconds / 60)} min`;
}

/** What happened to one person in a meeting: "Joined 10:42 · Left 10:58 · 16 min", "Didn't answer", and so on. */
export function meetingPersonLine(person: MeetingPerson, meeting: MeetingRecord, zone?: string): string {
  let line: string;
  if (person.outcome === "joined") {
    const left = person.left_at ?? meeting.ended_at;
    const parts = [`Joined ${formatTime(person.joined_at, zone)}`, `Left ${formatTime(left, zone)}`];
    const minutes = person.joined_at ? stayed(person.joined_at, left) : null;
    if (minutes) parts.push(minutes);
    line = parts.join(" · ");
  } else {
    line = { no_answer: "Didn't answer", declined: "Said no", failed: "Couldn't join" }[person.outcome] ?? humanize(person.outcome);
  }
  return person.dropped_by ? `${line} · Dropped by ${person.dropped_by}` : line;
}

/** How a meeting ended. */
export function meetingEndLine(meeting: MeetingRecord): string {
  if (meeting.end_reason === "last_left") return "Everyone left";
  if (meeting.end_reason === "lost") return "Keevah lost track of this meeting";
  return meeting.ended_by ? `Ended by ${meeting.ended_by}` : "Ended from the dashboard";
}

const NOTES_ENDINGS: Record<NonNullable<MeetingRecord["notes_ended_reason"]>, string> = {
  asked: "until she was asked to stop",
  limit: "until the time limit",
  meeting_ended: "until the meeting ended",
  failed: ". Her connection dropped",
};

/** What Keeva's notes did in a meeting; null when she wasn't asked to take notes. */
export function meetingNotesLine(meeting: MeetingRecord, zone?: string): string | null {
  if (!meeting.notes) return null;
  if (!meeting.notes_started_at) return "Keeva couldn't join. The meeting carries on.";
  const from = `Keeva took notes from ${formatTime(meeting.notes_started_at, zone)}`;
  const ending = meeting.notes_ended_reason ? NOTES_ENDINGS[meeting.notes_ended_reason] : null;
  if (!ending) return from;
  return ending.startsWith(".") ? `${from}${ending}` : `${from} ${ending}`;
}

/** Why an email wasn't sent, in words, for the codes Keevah writes. Anything else (an email server's own message) is shown as it is. */
export const DELIVERY_REASONS: Record<string, string> = {
  no_address: "No address on file",
  no_tls: "The email server isn't encrypted",
  not_allowed: "This address can't receive notes",
};

export const deliveryReason = (reason: string): string => (Object.hasOwn(DELIVERY_REASONS, reason) ? DELIVERY_REASONS[reason]! : reason);

/** A department named the way people say it: "Sales department". */
export function departmentLabel(name: string): string {
  const said = name.replace(/_/g, " ").trim();
  return said ? `${said.charAt(0).toUpperCase()}${said.slice(1)} department` : "Department";
}

const notSent = (code: string) => `No email sent: ${deliveryReason(code).replace(/^./, (c) => c.toLowerCase())}`;
const EMAIL_LINES: Record<NonNullable<MeetingRecord["email"]>, string> = {
  sent: "Notes emailed to the person who asked",
  no_address: notSent("no_address"),
  no_tls: notSent("no_tls"),
  not_allowed: notSent("not_allowed"),
  failed: "The notes email couldn't be sent",
};

/** What happened to the notes email, as one plain sentence; null when none was tried. */
export const meetingEmailLine = (meeting: MeetingRecord): string | null => (meeting.email ? EMAIL_LINES[meeting.email] ?? null : null);
