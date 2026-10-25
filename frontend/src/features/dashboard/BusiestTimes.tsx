import { Fragment, useId, useMemo, useState } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useNow } from "@/hooks/use-now";
import { SectionHead } from "./SectionHead";
import { WEEKDAYS, averageByWeekday, busiestIn, busiestSentence, heatStep } from "./breakdowns";
import { oneDecimal } from "./figures";
import { latestHour } from "./period";

// Whole class names, so Tailwind finds them.
const HEAT = ["bg-heat-0", "bg-heat-1", "bg-heat-2", "bg-heat-3", "bg-heat-4", "bg-heat-5"];
const HOURS = Array.from({ length: 24 }, (_, h) => h);
const hh = (h: number) => String(h).padStart(2, "0");

/**
 * Calls an hour by day of the week, on an average such day in the chosen dates, as six shades of one
 * blue, with a sentence reading it above and the same numbers as a table. The grid is a picture; the table
 * is the way through it by keyboard and screen reader. A single date has no grid, and shows nothing.
 * When the dates end today, today's hours after the current one (the latest among `zones`) haven't happened:
 * they average over the other times today's weekday falls, or read "Not yet", never as quiet hours.
 */
export function BusiestTimes({ grid, firstDay, lastDay, includesToday = false, zones = [], zoneNote }: {
  /** Calls added up over the dates, Monday first, 7 x 24 (`by_weekday_hour`); empty for a single date. */
  grid: number[][];
  /** The dates the grid covers (`first_day`, `last_day`), to count how often each weekday falls in them. */
  firstDay: string;
  lastDay: string;
  /** The dates end today (`includes_today`). */
  includesToday?: boolean;
  /** The time zones in view: the organisation's, or every organisation's in the group. */
  zones?: string[];
  /** Whose clock the hours are on: "each organisation on its own clock", "Dubai time". */
  zoneNote: string;
}) {
  const id = useId();
  const [showTable, setShowTable] = useState(false);
  const now = useNow();
  const hourNow = includesToday ? latestHour(zones, now) : null;
  const average = useMemo(
    () => averageByWeekday(grid, firstDay, lastDay, hourNow),
    [grid, firstDay, lastDay, hourNow],
  );
  if (average.length === 0) return null;
  const busiest = busiestIn(average);
  const sentence = busiestSentence(average);
  const inDates = WEEKDAYS.flatMap((_, day) => (average[day]![0] === null ? [] : [day]));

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
              aria-label={`Calls an hour by day of the week, on average. ${sentence}`}
              className="grid grid-cols-[2.25rem_repeat(24,minmax(0,1fr))] items-center gap-0.5"
            >
              <span />
              {HOURS.filter((h) => h % 3 === 0).map((h) => (
                <span key={h} className="col-span-3 text-[11px] text-muted-foreground tabular-nums">
                  {hh(h)}
                </span>
              ))}
              {average.map((row, day) => (
                <Fragment key={WEEKDAYS[day]}>
                  <span className="text-xs text-muted-foreground">{WEEKDAYS[day]!.slice(0, 3)}</span>
                  {row[0] === null ? (
                    // A weekday these dates don't include: not a quiet day, so no shade at all.
                    <span className="col-span-24 flex h-3.5 items-center text-[11px] text-muted-foreground md:h-[18px]">
                      Not in these dates
                    </span>
                  ) : (
                    row.map((calls, h) =>
                      calls === null ? (
                        // Later today, the only such day in the dates: not a quiet hour, so no shade either.
                        <div key={h} title={`${WEEKDAYS[day]} ${hh(h)}:00: not yet`} className="h-3.5 md:h-[18px]" />
                      ) : (
                        <div
                          key={h}
                          title={`${WEEKDAYS[day]} ${hh(h)}:00: ${oneDecimal(calls)} calls on average`}
                          className={cn("h-3.5 rounded-[2px] md:h-[18px]", HEAT[heatStep(calls, busiest)])}
                        />
                      ),
                    )
                  )}
                </Fragment>
              ))}
            </div>
            {/* The key to the shades; the table carries the numbers for anyone not seeing them. */}
            <p aria-hidden="true" className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground tabular-nums">
              <span className="mr-0.5">None</span>
              {HEAT.map((shade) => (
                <span key={shade} className={cn("h-3 w-[18px] rounded-[2px]", shade)} />
              ))}
              <span className="ml-0.5">up to {oneDecimal(busiest)} calls an hour, on average</span>
            </p>
          </>
        )}
        {busiest > 0 && (
          <Table className={cn("text-sm", !showTable && "sr-only")}>
            <caption className="sr-only">
              Busiest times: calls in each hour of each day of the week, on average over these dates
            </caption>
            <TableHeader>
              <TableRow>
                <TableHead scope="col" className="px-2">Hour</TableHead>
                {inDates.map((day) => (
                  <TableHead key={day} scope="col" className="px-2 text-right">
                    <span aria-hidden="true">{WEEKDAYS[day]!.slice(0, 3)}</span>
                    <span className="sr-only">{WEEKDAYS[day]}</span>
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody className="tabular-nums">
              {HOURS.map((h) => (
                <TableRow key={h}>
                  <th scope="row" className="px-2 py-1 text-left font-normal">{hh(h)}:00</th>
                  {inDates.map((day) => {
                    const calls = average[day]![h] ?? null;
                    return (
                      <TableCell key={day} className="px-2 py-1 text-right">
                        {calls === null ? (
                          <>
                            <span aria-hidden="true" className="text-muted-foreground">—</span>
                            <span className="sr-only">Not yet</span>
                          </>
                        ) : (
                          oneDecimal(calls)
                        )}
                      </TableCell>
                    );
                  })}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
    </section>
  );
}
