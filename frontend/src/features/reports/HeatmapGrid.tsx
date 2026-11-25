import { Fragment, useId } from "react";
import { cn } from "cn";
import { HEAT_SHADES, heatStep } from "@/features/dashboard/breakdowns";
import { SectionHead } from "@/features/dashboard/SectionHead";
import { pluralize } from "@/lib/format";
import type { Heatmap } from "./types";

/** "Busiest: Mon at 10:00, 10 calls.": the first busiest cell, reading row by row. Null when there are no calls. */
function busiestCell(heatmap: Heatmap): string | null {
  let best = { row: 0, col: 0, n: 0 };
  for (const [row, cells] of heatmap.values.entries()) {
    for (const [col, n] of cells.entries()) if (n > best.n) best = { row, col, n };
  }
  if (best.n === 0 || !heatmap.columns.length) return null;
  return `Busiest: ${heatmap.rows[best.row]} at ${heatmap.columns[best.col]}, ${pluralize(best.n, "call")}.`;
}

/** An hour column's label, short enough for 24 across a phone: "09:00" -> "09". */
const shortHour = (label: string) => label.replace(/:00$/, "");

/** Calls by weekday and hour in the six heat shades, with a sentence naming the busiest hour and a key. */
export function HeatmapGrid({ heatmap }: { heatmap: Heatmap }) {
  const id = useId();
  const sentence = busiestCell(heatmap);
  const most = Math.max(0, ...heatmap.values.flat());
  return (
    <section aria-labelledby={`${id}-title`} className="min-w-0 space-y-3">
      <SectionHead id={`${id}-title`} title={heatmap.title} />
      <div className="space-y-3 rounded-md border bg-card p-4">
        {sentence === null ? (
          <p className="py-10 text-center text-sm text-muted-foreground">No calls in these dates.</p>
        ) : (
          <>
            <p className="text-sm font-semibold">{sentence}</p>
            <div
              role="img"
              aria-label={heatmap.title}
              className="grid items-center gap-0.5"
              style={{ gridTemplateColumns: `2.25rem repeat(${heatmap.columns.length}, minmax(0, 1fr))` }}
            >
              <span />
              {heatmap.columns.map((col) => (
                <span key={col} className="truncate text-center text-[10px] text-muted-foreground tabular-nums">
                  {shortHour(col)}
                </span>
              ))}
              {heatmap.rows.map((row, r) => (
                <Fragment key={row}>
                  <span className="text-xs text-muted-foreground">{row}</span>
                  {heatmap.columns.map((col, c) => {
                    const n = heatmap.values[r]?.[c] ?? 0;
                    return (
                      <div
                        key={col}
                        title={`${row} ${col}: ${pluralize(n, "call")}`}
                        className={cn("h-3.5 rounded-[2px] md:h-[18px]", HEAT_SHADES[heatStep(n, most)])}
                      />
                    );
                  })}
                </Fragment>
              ))}
            </div>
            <p aria-hidden="true" className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground tabular-nums">
              <span className="mr-0.5">None</span>
              {HEAT_SHADES.map((shade) => (
                <span key={shade} className={cn("h-3 w-[18px] rounded-[2px]", shade)} />
              ))}
              <span className="ml-0.5">up to {pluralize(most, "call")} in one hour slot</span>
            </p>
          </>
        )}
      </div>
    </section>
  );
}
