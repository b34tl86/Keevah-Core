import { useId } from "react";
import { cn } from "cn";
import { RollingValue } from "@/features/board/RollingValue";
import { useNow } from "@/hooks/use-now";
import type { Bucket, Stats } from "./api";
import { count, hoursAndMinutes, minutesSeconds, wholeMinutes } from "./figures";
import { latestHour } from "./period";
import { Sparkline } from "./Sparkline";

/** What the chosen dates are compared with, in words. */
function comparedWith(stats: Stats): string {
  if (stats.includes_today) return stats.days === 1 ? "yesterday by this time" : `the ${stats.days} days before by this time`;
  return stats.days === 1 ? "the day before" : `the ${stats.days} days before`;
}

/** Under this many before (calls, minutes or seconds), a percentage says more than the figures do. */
const PLAIN_BELOW = 10;

const inCalls = (n: number) => `${count(n)} ${n === 1 ? "call" : "calls"}`;
const inMinutes = (n: number) => `${count(n)} min`;
/** The average call is shown as m:ss, so its change is too ("3:08"); under a minute, plain seconds ("45 s"). */
const inSeconds = (n: number) => (n < 60 ? `${count(n)} s` : minutesSeconds(n));

/**
 * "↑ 18% on the 24 days before". From fewer than 10 before, the plain difference in the tile's unit instead
 * ("↑ 32 calls on yesterday by this time"), so 1 call then and 33 now never reads "↑ 3200%". "Same as …" when
 * nothing changed. `ratio` is the API's (now - before) / before; `plain` says when a percentage would rest on
 * too little.
 */
function changeLine(
  now: number, before: number, ratio: number | null, versus: string, unit: (n: number) => string,
  plain = before < PLAIN_BELOW,
): string | undefined {
  if (plain) {
    const difference = now - before;
    if (difference === 0) return `Same as ${versus}`;
    return `${difference > 0 ? "↑" : "↓"} ${unit(Math.abs(difference))} on ${versus}`;
  }
  if (ratio === null) return undefined;
  const percent = Math.round(Math.abs(ratio) * 100);
  if (percent === 0) return `Same as ${versus}`;
  return `${ratio > 0 ? "↑" : "↓"} ${percent}% on ${versus}`;
}

/**
 * The buckets that have happened. A single date always comes back as 24 hours; when that date is today, the
 * hours still to come aren't "no calls", so the trend stops at the current local hour (the latest among
 * `zones`, each organisation being on its own clock).
 */
function bucketsSoFar(stats: Stats, zones: string[], now: number): Bucket[] {
  const hour = latestHour(zones, now);
  if (stats.granularity !== "hour" || !stats.includes_today || hour === null) return stats.buckets;
  return stats.buckets.filter((b) => b.index <= hour);
}

/** Each tile's trend, one point per chart bucket (the same buckets the calls chart draws). */
function trends(buckets: Bucket[]) {
  const calls = buckets.map((b) => Object.values(b.counts).reduce((sum, n) => sum + n, 0));
  return {
    calls,
    handled: buckets.map((b) => b.handled),
    abandoned: buckets.map((b) => b.abandoned),
    minutes: buckets.map((b) => b.seconds / 60),
    average: buckets.map((b, i) => (calls[i] ? b.seconds / calls[i]! : 0)),
  };
}

/**
 * The five numbers at the top of the dashboard, for the chosen dates, each with its trend across the chart's
 * hours or days. `zones` are the time zones in view (the organisation's, or every organisation's in the
 * group), so today's trends end at the current hour. `compact` (phones): three tiles a row in the order Calls, Handled,
 * Avg call, Hung up early, Minutes, each with a short label and no trend. Who is on the line now is in Live calls.
 */
export function HeadlineNumbers({ stats, zones = [], compact = false }: { stats: Stats; zones?: string[]; compact?: boolean }) {
  const now = useNow();
  const { totals, previous, change } = stats;
  const versus = comparedWith(stats);
  const minutes = wholeMinutes(totals.seconds);
  // An average of no calls isn't a figure, so there is nothing to compare when either side had none. An average
  // of fewer than 10 calls before is too few for a percentage, however long they were.
  const averageChange =
    totals.calls && previous.calls
      ? changeLine(
          totals.average_seconds, previous.average_seconds, change.average_seconds, versus, inSeconds,
          previous.average_seconds < PLAIN_BELOW || previous.calls < PLAIN_BELOW,
        )
      : undefined;
  const trend = trends(bucketsSoFar(stats, zones, now));
  const by = stats.granularity === "hour" ? "by hour" : "by day";
  const tiles = {
    calls: (
        <Tile
          key="calls"
          label="Calls received"
          short="Calls"
          compact={compact}
          value={count(totals.calls)}
          change={changeLine(totals.calls, previous.calls, change.calls, versus, inCalls)}
          trend={trend.calls}
          by={by}
        />
    ),
    handled: (
        <Tile
          key="handled"
          label="Handled by the receptionist"
          short="Handled"
          compact={compact}
          value={count(totals.handled)}
          note={totals.calls ? `${Math.round((totals.handled / totals.calls) * 100)}% of calls` : undefined}
          change={changeLine(totals.handled, previous.handled, change.handled, versus, inCalls)}
          trend={trend.handled}
          by={by}
        />
    ),
    hung: (
        <Tile
          key="hung"
          label="Hung up early"
          short="Hung up early"
          compact={compact}
          value={count(totals.abandoned)}
          note="before being helped"
          change={changeLine(totals.abandoned, previous.abandoned, change.abandoned, versus, inCalls)}
          trend={trend.abandoned}
          by={by}
        />
    ),
    minutes: (
        <Tile
          key="minutes"
          label="Minutes on the phone"
          short="Minutes"
          compact={compact}
          value={count(minutes)}
          note={minutes >= 60 ? hoursAndMinutes(minutes) : undefined}
          change={changeLine(minutes, wholeMinutes(previous.seconds), change.seconds, versus, inMinutes)}
          trend={trend.minutes}
          by={by}
        />
    ),
    average: (
        <Tile
          key="average"
          label="Average call"
          short="Avg call"
          compact={compact}
          value={minutesSeconds(totals.average_seconds)}
          note="minutes : seconds"
          change={averageChange}
          trend={trend.average}
          by={by}
        />
    ),
  };
  // Phones put the average call before the two lesser figures.
  const order = compact
    ? [tiles.calls, tiles.handled, tiles.average, tiles.hung, tiles.minutes]
    : [tiles.calls, tiles.handled, tiles.hung, tiles.minutes, tiles.average];
  return (
    <section aria-label="Headline numbers" className={cn(compact ? "grid grid-cols-3 gap-2" : "grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5 [&>:last-child]:col-span-2 md:[&>:last-child]:col-span-1")}>
      {order}
    </section>
  );
}

function Tile({ label, short, compact, value, note, change, trend, by }: {
  label: string;
  short: string;
  compact: boolean;
  value: string;
  note?: string;
  change?: string;
  trend: number[];
  by: string;
}) {
  const id = useId();
  if (compact) {
    // Phones: the short label on one line, the figure and its change; the full label is the group's name.
    return (
      <div role="group" aria-label={label} className="flex min-w-0 flex-col gap-0.5 rounded-md border bg-card px-3 py-2">
        <p aria-hidden="true" className="truncate text-xs text-muted-foreground">
          {short}
        </p>
        <p className="text-xl leading-tight font-semibold tracking-[-0.02em] tabular-nums">
          <RollingValue value={value} />
        </p>
        {change && <p className="text-[0.6875rem] leading-tight text-muted-foreground tabular-nums">{change}</p>}
      </div>
    );
  }
  // The trend sits at the foot of the tile, so a row of tiles lines their trends up.
  return (
    <div role="group" aria-labelledby={id} className="flex flex-col justify-between gap-2 rounded-md border bg-card px-4 py-3">
      <div>
        <p id={id} className="text-sm text-muted-foreground">
          {label}
        </p>
        <p className="mt-1 text-[1.75rem] leading-tight font-semibold tracking-[-0.02em] tabular-nums">
          <RollingValue value={value} />
        </p>
        {note && <p className="mt-1 text-xs text-muted-foreground">{note}</p>}
        {change && <p className="mt-0.5 text-xs text-muted-foreground tabular-nums">{change}</p>}
      </div>
      <Sparkline values={trend} label={`${label}, ${by}`} />
    </div>
  );
}
