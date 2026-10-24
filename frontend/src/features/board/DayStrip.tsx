import { cn } from "cn";
import { minutesInZone, minutesOf, parseUtc, pluralize } from "@/lib/format";

const DAY = 24 * 60;
const pct = (minutes: number) => `${(Math.min(Math.max(minutes, 0), DAY) / DAY) * 100}%`;

/**
 * An organisation's day as a fixed 24-hour strip in its own time zone: opening hours are filled spans,
 * each call is a tick, and a short bar marks now. Closed and busy read at a glance.
 */
export function DayStrip({
  hours,
  hoursSet,
  callTimes,
  zone,
  now,
  scale = false,
  className,
}: {
  hours: string[][];
  hoursSet: boolean;
  callTimes: string[];
  zone: string;
  now: number;
  /** Show 00 / 06 / 12 / 18 / 24 under the strip (the organisation page; the board keeps it bare). */
  scale?: boolean;
  className?: string;
}) {
  const spans = hoursSet ? hours : [["00:00", "24:00"]];
  const ticks = callTimes.map((t) => parseUtc(t)).filter((d): d is Date => d !== null);
  const opening = hoursSet
    ? hours.length
      ? `Open ${hours.map(([from, to]) => `${from} to ${to}`).join(" and ")}`
      : "Closed all day"
    : "Always open";
  return (
    <div className={cn("w-full", className)}>
      <div
        role="img"
        aria-label={`${opening}; ${pluralize(ticks.length, "call")} today`}
        className="relative h-4 overflow-hidden rounded-[3px] bg-muted"
      >
        {[6, 12, 18].map((h) => (
          <span key={h} aria-hidden="true" className="absolute inset-y-0 w-px bg-border" style={{ left: pct(h * 60) }} />
        ))}
        {spans.map(([from = "00:00", to = "24:00"]) => (
          <span
            key={`${from}-${to}`}
            aria-hidden="true"
            className={cn("absolute inset-y-0", hoursSet ? "bg-tone-success-bg" : "bg-tone-success-bg/60")}
            style={{ left: pct(minutesOf(from)), width: pct(minutesOf(to) - minutesOf(from)) }}
          />
        ))}
        {ticks.map((at, i) => (
          <span
            key={i}
            aria-hidden="true"
            className="absolute inset-y-[4px] w-[2px] rounded-full bg-foreground/55"
            style={{ left: pct(minutesInZone(zone, at)) }}
          />
        ))}
        <span
          aria-hidden="true"
          className="absolute inset-y-0 w-[5px] -translate-x-1/2 border-x border-foreground/80 bg-wayfinding"
          style={{ left: pct(minutesInZone(zone, now)) }}
        />
      </div>
      {scale && (
        <div aria-hidden="true" className="mt-1 flex justify-between text-xs text-muted-foreground tabular-nums">
          {["00", "06", "12", "18", "24"].map((h) => (
            <span key={h}>{h}</span>
          ))}
        </div>
      )}
    </div>
  );
}
