// Labels and badge tones for every status-like value, in one place.
import type { Disposition, LiveStatus, Role } from "@/types/api";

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
};

export const DISPOSITION_ORDER: Disposition[] = ["completed", "transferred", "voicemail", "abandoned"];

export const ROLES: Record<Role, { label: string; tone: Tone; description: string }> = {
  super_admin: { label: "Super admin", tone: "violet", description: "Platform-wide access" },
  admin: { label: "Admin", tone: "indigo", description: "Manage users and reception settings" },
  viewer: { label: "Viewer", tone: "neutral", description: "Read-only call logs" },
};

export const LIVE_STATUSES: Record<LiveStatus, { label: string; tone: Tone }> = {
  answered: { label: "Greeting caller", tone: "indigo" },
  in_progress: { label: "In conversation", tone: "indigo" },
  transferring: { label: "Warm transfer", tone: "info" },
  voicemail: { label: "Taking a message", tone: "warning" },
  ending: { label: "Wrapping up", tone: "neutral" },
  ended: { label: "Ended", tone: "neutral" },
};

export function liveStatus(status: LiveStatus | null | undefined) {
  return LIVE_STATUSES[status ?? "in_progress"] ?? LIVE_STATUSES.in_progress;
}
