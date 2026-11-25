import { useId, useState } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { SectionHead } from "@/features/dashboard/SectionHead";
import { seriesColor } from "./format";
import type { StackedBars } from "./types";

const count = (n: number) => n.toLocaleString("en-GB");

/**
 * One bar per row, split into its series in their order, all scaled to the longest row's total. Hand-drawn in
 * CSS: no chart library, so the page stays as light as the dashboard on a phone. The bars are a picture; the
 * same numbers as a table are the way through them by keyboard and screen reader (as BusiestTimes does). With no
 * bars it says `empty` instead, as HeatmapGrid does.
 */
export function StackedBarsChart({ bars, empty = "No calls in these dates." }: { bars: StackedBars; empty?: string }) {
  const id = useId();
  const [showTable, setShowTable] = useState(false);
  const most = Math.max(0, ...bars.rows.map((row) => row.total));
  if (!bars.rows.length) {
    return (
      <section aria-labelledby={`${id}-title`} className="min-w-0 space-y-3 break-inside-avoid">
        <SectionHead id={`${id}-title`} title={bars.title} />
        <div className="rounded-md border bg-card p-4">
          <p className="py-10 text-center text-sm text-muted-foreground">{empty}</p>
        </div>
      </section>
    );
  }
  return (
    <section aria-labelledby={`${id}-title`} className="min-w-0 space-y-3 break-inside-avoid">
      <SectionHead id={`${id}-title`} title={bars.title}>
        <Button type="button" variant="ghost" size="sm" className="ml-auto print:hidden" aria-expanded={showTable}
                onClick={() => setShowTable((s) => !s)}>
          {showTable ? "Hide the table" : "Show as a table"}
        </Button>
      </SectionHead>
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
                      title={`${row.label}, ${series.label}: ${count(n)}`}
                      // A line of the card's colour between neighbours: the series' hues alone are too close to tell apart.
                      className="h-full border-l border-card first:border-l-0"
                      style={{ width: `${(n / most) * 100}%`, background: seriesColor(i) }}
                    />
                  );
                })}
              </div>
              <span className="text-right font-semibold tabular-nums">{count(row.total)}</span>
            </div>
          ))}
        </div>
        <Table aria-label={bars.title} className={cn("text-sm", !showTable && "sr-only")}>
          <TableHeader>
            <TableRow>
              <TableHead scope="col" className="px-2">Department</TableHead>
              {bars.series.map((series) => (
                <TableHead key={series.key} scope="col" className="px-2 text-right">{series.label}</TableHead>
              ))}
              <TableHead scope="col" className="px-2 text-right">Total</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody className="tabular-nums">
            {bars.rows.map((row) => (
              <TableRow key={row.label}>
                <th scope="row" className="px-2 py-1 text-left font-normal">{row.label}</th>
                {bars.series.map((series, i) => (
                  <TableCell key={series.key} className="px-2 py-1 text-right">{count(row.values[i] ?? 0)}</TableCell>
                ))}
                <TableCell className="px-2 py-1 text-right font-semibold">{count(row.total)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}
