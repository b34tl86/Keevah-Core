import { TriangleAlertIcon } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "cn";
import { DISPOSITIONS, MEMBER_ROLES, ROLES, roleLabel, TONE_CLASSES, type Tone } from "@/lib/status";
import type { Disposition, Role, RoleKey } from "@/types/api";

export function ToneBadge({
  tone,
  children,
  dot = false,
  className,
}: {
  tone: Tone;
  children: ReactNode;
  dot?: boolean;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex h-5 shrink-0 items-center gap-1.5 rounded-full px-2 text-xs font-medium whitespace-nowrap",
        TONE_CLASSES[tone],
        className,
      )}
    >
      {/* A still dot: on this board nothing moves except a value that changed. */}
      {dot && <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />}
      {children}
    </span>
  );
}

export function DispositionBadge({ value }: { value: Disposition }) {
  const d = DISPOSITIONS[value] ?? { label: value, tone: "neutral" as const };
  return <ToneBadge tone={d.tone}>{d.label}</ToneBadge>;
}

/** A test call placed from Setup: a plain word in a neutral pill, since a test is neither good nor bad. */
export function TestBadge() {
  return <ToneBadge tone="neutral">Test</ToneBadge>;
}

/** The caller tried to get the receptionist's instructions out of it: amber, since an admin may want to look. */
export function FlaggedBadge() {
  return <ToneBadge tone="warning">Asked for instructions</ToneBadge>;
}

/** The call looks like spam (issue #35); the reason is in the call's sheet. */
export function SpamBadge() {
  return <ToneBadge tone="warning">Likely spam</ToneBadge>;
}

/** The call became a meeting (#57): a plain word in a neutral pill, since it is neither good nor bad. */
export function MeetingBadge() {
  return <ToneBadge tone="neutral">Meeting</ToneBadge>;
}

/** The call was not in English only (#54): "Spoken in Arabic". */
export function SpokenBadge({ text }: { text: string }) {
  return <ToneBadge tone="neutral">{text}</ToneBadge>;
}

/**
 * The caller was frustrated or stuck (issue #42). Red with an alert icon and the words themselves, so it never relies
 * on colour alone.
 */
export function NeedsAttentionBadge({ className }: { className?: string }) {
  return (
    <ToneBadge tone="danger" className={className}>
      <TriangleAlertIcon aria-hidden="true" className="size-3" />
      Needs attention
    </ToneBadge>
  );
}

/** A member role ("Owner"), "Operator", or a legacy account role until those go. An unknown role (a custom one, or an
 * account whose roles live on its memberships) shows its own name, never a crash. */
export function RoleBadge({ role, label }: { role: Role | RoleKey | "operator" | (string & {}); label?: string }) {
  const known = (MEMBER_ROLES as Record<string, { tone: Tone }>)[role] ?? (ROLES as Record<string, { tone: Tone }>)[role];
  return <ToneBadge tone={known?.tone ?? "neutral"}>{label ?? roleLabel(role)}</ToneBadge>;
}

export type StateTone = "success" | "warning" | "danger" | "progress" | "neutral";

const STATE_DOT: Record<StateTone, string> = {
  success: "bg-tone-success-fg",
  warning: "bg-tone-warning-fg",
  danger: "bg-tone-danger-fg",
  progress: "bg-tone-info-fg",
  neutral: "border border-muted-foreground",
};
const STATE_WORD: Record<StateTone, string> = {
  success: "text-tone-success-fg",
  warning: "text-tone-warning-fg",
  danger: "text-tone-danger-fg",
  progress: "text-foreground",
  neutral: "text-muted-foreground",
};

/** A state as a still dot plus a plain word ("● Down", "● Resolved"); a neutral state gets a hollow dot. */
export function StateWord({ tone, children, className }: { tone: StateTone; children: ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 font-semibold", STATE_WORD[tone], className)}>
      <span aria-hidden="true" className={cn("size-2 shrink-0 rounded-full", STATE_DOT[tone])} />
      {children}
    </span>
  );
}

/** Active / inactive with a dot and text, never colour alone. */
export function ActiveBadge({ active, labels = ["Active", "Inactive"] }: { active: boolean; labels?: [string, string] }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-sm", active ? "text-foreground" : "text-muted-foreground")}>
      <span
        aria-hidden="true"
        className={cn("size-2 rounded-full", active ? "bg-tone-success-fg" : "border border-muted-foreground")}
      />
      {active ? labels[0] : labels[1]}
    </span>
  );
}
