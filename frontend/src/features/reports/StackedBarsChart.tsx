import { useId } from "react";
import { SectionHead } from "@/features/dashboard/SectionHead";
import type { StackedBars } from "./types";

const seriesColor = (i: number) => `var(--series-${(i % 8) + 1})`;

/**
 * One bar per row, split into its series in their order, all scaled to the longest row's total. Hand-drawn in
 * CSS: no chart library, so the page stays as light as the dashboard on a phone.
 */
export function StackedBarsChart({ bars }: { bars: StackedBars }) {
  const id = useId();
  const most = Math.max(0, ...bars.rows.map((row) => row.total));
  return (
    <section aria-labelledby={`${id}-title`} className="min-w-0 space-y-3">
      <SectionHead id={`${id}-title`} title={bars.title} />
      <div className="space-y-4 rounded-md border bg-card p-4">
        <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          {bars.series.map((series, i) => (
            <li key={series.key} className="flex items-center gap-1.5">
              <span aria-hidden="true" className="size-2.5 rounded-[2px]" style={{ background: seriesColor(i) }} />
              {series.label}
            </li>
          ))}
        </ul>
        <div role="img" aria-label={bars.title} className="space-y-2">
          {bars.rows.map((row) => (
            <div
              key={row.label}
              className="grid grid-cols-[minmax(0,7rem)_minmax(0,1fr)_3rem] items-center gap-3 text-sm sm:grid-cols-[9.5rem_minmax(0,1fr)_4.5rem]"
            >
              <span className="truncate" title={row.label}>{row.label}</span>
              <div className="flex h-4 overflow-hidden rounded-[2px] bg-muted">
                {most > 0 && row.values.map((n, i) => {
                  const series = bars.series[i];
                  if (!series || n <= 0) return null;
                  return (
                    <div
                      key={series.key}
                      title={`${row.label}, ${series.label}: ${n}`}
                      className="h-full"
                      style={{ width: `${(n / most) * 100}%`, background: seriesColor(i) }}
                    />
                  );
                })}
              </div>
              <span className="text-right font-semibold tabular-nums">{row.total.toLocaleString("en-GB")}</span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
