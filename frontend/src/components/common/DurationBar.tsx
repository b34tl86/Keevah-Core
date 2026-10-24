import { formatDuration } from "@/lib/format";

const FULL = 3 * 60; // most calls are under three minutes; that fills the bar and longer calls run to the end

/** A call's length drawn to scale beside its figure, so long calls stand out before the numbers are read. */
export function DurationBar({ seconds }: { seconds: number | null | undefined }) {
  const value = Math.max(0, seconds ?? 0);
  return (
    <span className="inline-flex items-center justify-end gap-2.5">
      <span aria-hidden="true" className="relative hidden h-1.5 w-16 overflow-hidden rounded-full bg-muted sm:block">
        <span
          className={value >= FULL ? "absolute inset-y-0 left-0 w-full bg-foreground/80" : "absolute inset-y-0 left-0 bg-foreground/45"}
          style={value >= FULL ? undefined : { width: `${Math.max(4, (value / FULL) * 100)}%` }}
        />
      </span>
      <span className="tabular-nums">{formatDuration(value)}</span>
    </span>
  );
}
