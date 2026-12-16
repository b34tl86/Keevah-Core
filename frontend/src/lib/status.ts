// Labels and badge tones for every status-like value, in one place.
import type { Disposition, LiveCall, LiveStatus, MemberRole, Role, SpamReason } from "@/types/api";

export type Tone = "success" | "info" | "warning" | "danger" | "violet" | "indigo" | "neutral";

export const TONE_CLASSES: Record<Tone, string> = {
  success: "bg-tone-success-bg text-tone-success-fg",
  info: "bg-tone-info-bg text-tone-info-fg",
  warning: "bg-tone-warning-bg text-tone-warning-fg",
  danger: "bg-tone-danger-bg text-tone-danger-fg",
  violet: "bg-tone-violet-bg text-tone-violet-fg",
  indigo: "bg-tone-indigo-bg text-tone-indigo-fg",
  neutral: "bg-tone-neutral-bg text-tone-neutral-fg",
};

export const DISPOSITIONS: Record<Disposition, { label: string; tone: Tone; description: string }> = {
  completed: { label: "Completed", tone: "success", description: "Handled by the AI receptionist" },
  transferred: { label: "Transferred", tone: "info", description: "Warm-transferred to staff" },
  voicemail: { label: "Message taken", tone: "warning", description: "Caller left a message" },
  abandoned: { label: "Abandoned", tone: "danger", description: "Caller hung up early" },
  blocked: { label: "Blocked", tone: "neutral", description: "On a blocklist: turned away before the AI answered" },
};

export const DISPOSITION_ORDER: Disposition[] = ["completed", "transferred", "voicemail", "abandoned", "blocked"];

/** Why a call looks like spam (issue #35), in plain words. */
export const SPAM_REASONS: Record<SpamReason, string> = {
  no_speech: "The caller said nothing",
  short_repeat: "Very short calls, again and again, from this number",
  many_calls: "Many calls from this number in a short time",
};

export const ROLES: Record<Role, { label: string; tone: Tone; description: string }> = {
  super_admin: { label: "Super admin", tone: "violet", description: "Platform-wide access" },
  admin: { label: "Admin", tone: "indigo", description: "Manage users and reception settings" },
  viewer: { label: "Viewer", tone: "neutral", description: "Read-only call logs" },
};

/** The roles people have in an organisation, and operators. Any other role name (a custom role) shows as itself. */
export const MEMBER_ROLES: Record<MemberRole | "operator", { label: string; tone: Tone; description: string }> = {
  owner: { label: "Owner", tone: "violet", description: "Everything, including other owners" },
  admin: { label: "Admin", tone: "indigo", description: "Everything except managing owners" },
  manager: { label: "Manager", tone: "info", description: "Calls, departments, opening hours and knowledge" },
  receptionist: { label: "Receptionist", tone: "success", description: "Live calls, call logs and messages; takes calls to their own phone" },
  staff: { label: "Staff", tone: "neutral", description: "Calls and messages, read only" },
  operator: { label: "Operator", tone: "violet", description: "Runs Keevah for every organisation" },
};

/** "front_desk" -> "Front desk": a role name we have no label for. */
export function roleLabel(role: string): string {
  const known = (MEMBER_ROLES as Record<string, { label: string }>)[role] ?? (ROLES as Record<string, { label: string }>)[role];
  if (known) return known.label;
  const words = role.replaceAll("_", " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const LIVE_STATUSES: Record<LiveStatus, { label: string; tone: Tone }> = {
  answered: { label: "Greeting caller", tone: "indigo" },
  in_progress: { label: "In conversation", tone: "indigo" },
  transferring: { label: "Warm transfer", tone: "info" },
  voicemail: { label: "Taking a message", tone: "warning" },
  meeting: { label: "Meeting", tone: "info" },
  ending: { label: "Wrapping up", tone: "neutral" },
  ended: { label: "Ended", tone: "neutral" },
};

export function liveStatus(status: LiveStatus | null | undefined) {
  return LIVE_STATUSES[status ?? "in_progress"] ?? LIVE_STATUSES.in_progress;
}

/** liveStatus for a live card: a meeting also says how many people are in it ("Meeting · 3 people"). */
export function liveCallStatus(call: Pick<LiveCall, "status" | "meeting">) {
  const base = liveStatus(call.status);
  if (call.status !== "meeting") return base;
  const n = call.meeting?.people.filter((p) => p.state === "in").length;
  return n === undefined ? base : { ...base, label: `Meeting · ${n} ${n === 1 ? "person" : "people"}` };
}
