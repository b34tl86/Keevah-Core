import { Fragment, useId, useState } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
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

/** An hour column's label: "09:00" -> "09". */
const shortHour = (label: string) => label.replace(/:00$/, "");

/**
 * Calls by weekday and hour in the six heat shades, with a sentence naming the busiest hour and a key. The grid is a
 * picture; the same numbers as a table are the way through it by keyboard and screen reader (as BusiestTimes does).
 */
export function HeatmapGrid({ heatmap }: { heatmap: Heatmap }) {
  const id = useId();
  const [showTable, setShowTable] = useState(false);
  const sentence = busiestCell(heatmap);
  const most = Math.max(0, ...heatmap.values.flat());
  return (
    <section aria-labelledby={`${id}-title`} className="min-w-0 space-y-3 break-inside-avoid">
      <SectionHead id={`${id}-title`} title={heatmap.title}>
        {sentence !== null && (
          <Button type="button" variant="ghost" size="sm" className="ml-auto print:hidden" aria-expanded={showTable}
                  onClick={() => setShowTable((s) => !s)}>
            {showTable ? "Hide the table" : "Show as a table"}
          </Button>
        )}
      </SectionHead>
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
              {/* A phone has room for every third hour, each across its three columns (as BusiestTimes); from sm, every hour. */}
              {heatmap.columns.map((col, c) =>
                c % 3 === 0 ? (
                  <span key={`phone-${col}`} className="text-[11px] text-muted-foreground tabular-nums sm:hidden"
                        style={{ gridColumn: `span ${Math.min(3, heatmap.columns.length - c)}` }}>
                    {shortHour(col)}
                  </span>
                ) : null,
              )}
              {heatmap.columns.map((col) => (
                <span key={col} className="hidden text-center text-[10px] text-muted-foreground tabular-nums sm:block">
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
            <Table aria-label={heatmap.title} className={cn("text-sm", !showTable && "sr-only")}>
              <TableHeader>
                <TableRow>
                  <TableHead scope="col" className="px-2">Day</TableHead>
                  {heatmap.columns.map((col) => (
                    <TableHead key={col} scope="col" className="px-2 text-right">{col}</TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody className="tabular-nums">
                {heatmap.rows.map((row, r) => (
                  <TableRow key={row}>
                    <th scope="row" className="px-2 py-1 text-left font-normal">{row}</th>
                    {heatmap.columns.map((col, c) => (
                      <TableCell key={col} className="px-2 py-1 text-right">
                        {(heatmap.values[r]?.[c] ?? 0).toLocaleString("en-GB")}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </>
        )}
      </div>
    </section>
  );
}
