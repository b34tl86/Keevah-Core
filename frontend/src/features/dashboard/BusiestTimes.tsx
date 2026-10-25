import { Fragment, useId, useState } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { SectionHead } from "./SectionHead";
import { WEEKDAYS, busiestIn, busiestSentence, darkestFrom, heatStep } from "./breakdowns";
import { count } from "./figures";

// Whole class names, so Tailwind finds them.
const HEAT = ["bg-heat-0", "bg-heat-1", "bg-heat-2", "bg-heat-3", "bg-heat-4", "bg-heat-5"];
const HOURS = Array.from({ length: 24 }, (_, h) => h);
const hh = (h: number) => String(h).padStart(2, "0");

/**
 * Calls by day of the week and hour over the chosen dates, as six shades of one blue, with a sentence
 * reading it above and the same numbers as a table. The grid is a picture; the table is the way through it
 * by keyboard and screen reader.
 */
export function BusiestTimes({ grid, zoneNote }: {
  /** Calls, Monday first, 7 x 24 (by_weekday_hour). */
  grid: number[][];
  /** Whose clock the hours are on: "each organisation on its own clock", "Dubai time". */
  zoneNote: string;
}) {
  const id = useId();
  const [showTable, setShowTable] = useState(false);
  const busiest = busiestIn(grid);
  const sentence = busiestSentence(grid);
  const rows = WEEKDAYS.map((_, day) => grid[day] ?? []);

  return (
    <section aria-labelledby={`${id}-title`} className="min-w-0 space-y-3">
      <SectionHead id={`${id}-title`} title="Busiest times" note={zoneNote}>
        {busiest > 0 && (
          <Button type="button" variant="ghost" size="sm" className="ml-auto" aria-expanded={showTable}
                  onClick={() => setShowTable((s) => !s)}>
            {showTable ? "Hide the table" : "Show as a table"}
          </Button>
        )}
      </SectionHead>
      <div className="space-y-3 rounded-md border bg-card p-4">
        {busiest === 0 ? (
          <p className="py-10 text-center text-sm text-muted-foreground">{sentence}</p>
        ) : (
          <>
            <p className="text-sm font-semibold">{sentence}</p>
            <div
              role="img"
              aria-label={`Calls by day of the week and hour. ${sentence}`}
              className="grid grid-cols-[2.25rem_repeat(24,minmax(0,1fr))] items-center gap-0.5"
            >
              <span />
              {HOURS.filter((h) => h % 3 === 0).map((h) => (
                <span key={h} className="col-span-3 text-[11px] text-muted-foreground tabular-nums">
                  {hh(h)}
                </span>
              ))}
              {rows.map((row, day) => (
                <Fragment key={WEEKDAYS[day]}>
                  <span className="text-xs text-muted-foreground">{WEEKDAYS[day]!.slice(0, 3)}</span>
                  {HOURS.map((h) => {
                    const calls = row[h] ?? 0;
                    return (
                      <div
                        key={h}
                        title={`${WEEKDAYS[day]} ${hh(h)}:00: ${count(calls)} ${calls === 1 ? "call" : "calls"}`}
                        className={cn("h-3.5 rounded-[2px] md:h-[18px]", HEAT[heatStep(calls, busiest)])}
                      />
                    );
                  })}
                </Fragment>
              ))}
            </div>
            {/* The key to the shades; the table carries the numbers for anyone not seeing them. */}
            <p aria-hidden="true" className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground tabular-nums">
              <span className="mr-0.5">None</span>
              {HEAT.map((shade) => (
                <span key={shade} className={cn("h-3 w-[18px] rounded-[2px]", shade)} />
              ))}
              <span className="ml-0.5">
                {count(darkestFrom(busiest))}+ {darkestFrom(busiest) === 1 ? "call" : "calls"} an hour
              </span>
            </p>
          </>
        )}
        {busiest > 0 && (
          <Table className={cn("text-sm", !showTable && "sr-only")}>
            <caption className="sr-only">
              Busiest times: calls in each hour of each day of the week, added up over these dates
            </caption>
            <TableHeader>
              <TableRow>
                <TableHead scope="col" className="px-2">Hour</TableHead>
                {WEEKDAYS.map((name) => (
                  <TableHead key={name} scope="col" className="px-2 text-right">
                    <span aria-hidden="true">{name.slice(0, 3)}</span>
                    <span className="sr-only">{name}</span>
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody className="tabular-nums">
              {HOURS.map((h) => (
                <TableRow key={h}>
                  <th scope="row" className="px-2 py-1 text-left font-normal">{hh(h)}:00</th>
                  {rows.map((row, day) => (
                    <TableCell key={WEEKDAYS[day]} className="px-2 py-1 text-right">{count(row[h] ?? 0)}</TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
    </section>
  );
}
