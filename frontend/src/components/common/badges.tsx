import type { ReactNode } from "react";
import { cn } from "cn";
import { DISPOSITIONS, ROLES, TONE_CLASSES, type Tone } from "@/lib/status";
import type { Disposition, Role } from "@/types/api";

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

export function RoleBadge({ role }: { role: Role }) {
  const r = ROLES[role];
  return <ToneBadge tone={r.tone}>{r.label}</ToneBadge>;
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
