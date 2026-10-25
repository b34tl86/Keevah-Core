import { useId } from "react";
import { cn } from "cn";
import type { Stats } from "./api";
import { count, hoursAndMinutes, minutesSeconds, wholeMinutes } from "./figures";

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

/** The six numbers at the top of the dashboard, for the chosen dates; "On the line now" is always live. */
export function HeadlineNumbers({ stats, live }: { stats: Stats; live: number }) {
  const { totals, change } = stats;
  const versus = comparedWith(stats);
  const minutes = wholeMinutes(totals.seconds);
  return (
    <section aria-label="Headline numbers" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      <Tile label="Calls received" value={count(totals.calls)} change={changeLine(change.calls, versus)} />
      <Tile
        label="Handled by the receptionist"
        value={count(totals.handled)}
        note={totals.calls ? `${Math.round((totals.handled / totals.calls) * 100)}% of calls` : undefined}
        change={changeLine(change.handled, versus)}
      />
      <Tile
        label="Hung up early"
        value={count(totals.abandoned)}
        note="before being helped"
        change={changeLine(change.abandoned, versus)}
      />
      <Tile
        label="Minutes on the phone"
        value={count(minutes)}
        note={minutes >= 60 ? hoursAndMinutes(minutes) : undefined}
        change={changeLine(change.seconds, versus)}
      />
      <Tile
        label="Average call"
        value={minutesSeconds(totals.average_seconds)}
        note="minutes : seconds"
        change={changeLine(change.average_seconds, versus)}
      />
      <Tile label="On the line now" value={count(live)} note="right now, whatever the dates" live={live > 0} />
    </section>
  );
}

function Tile({ label, value, note, change, live = false }: {
  label: string;
  value: string;
  note?: string;
  change?: string;
  live?: boolean;
}) {
  const id = useId();
  return (
    <div role="group" aria-labelledby={id} className="rounded-md border bg-card px-4 py-3">
      <p id={id} className="text-sm text-muted-foreground">
        {label}
      </p>
      <p className={cn("mt-1 text-[1.75rem] leading-tight font-semibold tracking-[-0.02em] tabular-nums", live && "text-tone-success-fg")}>
        {value}
      </p>
      {note && <p className="mt-1 text-xs text-muted-foreground">{note}</p>}
      {change && <p className="mt-0.5 text-xs text-muted-foreground tabular-nums">{change}</p>}
    </div>
  );
}
