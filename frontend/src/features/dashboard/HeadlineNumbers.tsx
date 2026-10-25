import { useId } from "react";
import type { Bucket, Stats } from "./api";
import { count, hoursAndMinutes, minutesSeconds, wholeMinutes } from "./figures";
import { Sparkline } from "./Sparkline";

/** What the chosen dates are compared with, in words. */
function comparedWith(stats: Stats): string {
  if (stats.includes_today) return stats.days === 1 ? "yesterday by this time" : `the ${stats.days} days before by this time`;
  return stats.days === 1 ? "the day before" : `the ${stats.days} days before`;
}

/** "↑ 18% on the 24 days before"; nothing when there was nothing before to compare with. */
function changeLine(ratio: number | null, versus: string): string | undefined {
  if (ratio === null) return undefined;
  if (ratio === 0) return `Same as ${versus}`;
  return `${ratio > 0 ? "↑" : "↓"} ${Math.round(Math.abs(ratio) * 100)}% on ${versus}`;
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
 * hours or days. Who is on the line now is in Live calls.
 */
export function HeadlineNumbers({ stats }: { stats: Stats }) {
  const { totals, change } = stats;
  const versus = comparedWith(stats);
  const minutes = wholeMinutes(totals.seconds);
  const trend = trends(stats.buckets);
  const by = stats.granularity === "hour" ? "by hour" : "by day";
  return (
    <section aria-label="Headline numbers" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      <Tile
        label="Calls received"
        value={count(totals.calls)}
        change={changeLine(change.calls, versus)}
        trend={trend.calls}
        by={by}
      />
      <Tile
        label="Handled by the receptionist"
        value={count(totals.handled)}
        note={totals.calls ? `${Math.round((totals.handled / totals.calls) * 100)}% of calls` : undefined}
        change={changeLine(change.handled, versus)}
        trend={trend.handled}
        by={by}
      />
      <Tile
        label="Hung up early"
        value={count(totals.abandoned)}
        note="before being helped"
        change={changeLine(change.abandoned, versus)}
        trend={trend.abandoned}
        by={by}
      />
      <Tile
        label="Minutes on the phone"
        value={count(minutes)}
        note={minutes >= 60 ? hoursAndMinutes(minutes) : undefined}
        change={changeLine(change.seconds, versus)}
        trend={trend.minutes}
        by={by}
      />
      <Tile
        label="Average call"
        value={minutesSeconds(totals.average_seconds)}
        note="minutes : seconds"
        change={changeLine(change.average_seconds, versus)}
        trend={trend.average}
        by={by}
      />
    </section>
  );
}

function Tile({ label, value, note, change, trend, by }: {
  label: string;
  value: string;
  note?: string;
  change?: string;
  trend: number[];
  by: string;
}) {
  const id = useId();
  // The trend sits at the foot of the tile, so a row of tiles lines their trends up.
  return (
    <div role="group" aria-labelledby={id} className="flex flex-col justify-between gap-2 rounded-md border bg-card px-4 py-3">
      <div>
        <p id={id} className="text-sm text-muted-foreground">
          {label}
        </p>
        <p className="mt-1 text-[1.75rem] leading-tight font-semibold tracking-[-0.02em] tabular-nums">{value}</p>
        {note && <p className="mt-1 text-xs text-muted-foreground">{note}</p>}
        {change && <p className="mt-0.5 text-xs text-muted-foreground tabular-nums">{change}</p>}
      </div>
      <Sparkline values={trend} label={`${label}, ${by}`} />
    </div>
  );
}
