import { useLocation } from "react-router";
import type { BoardRow } from "@/features/board/api";
import { DayStrip } from "@/features/board/DayStrip";
import { IdentityPlate, LastCall, LocalClock, StatusWord } from "@/features/board/parts";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useNow } from "@/hooks/use-now";
import type { Stats } from "./api";
import { count, minutesSeconds, wholeMinutes } from "./figures";

/** Every organisation for the chosen dates, busiest first, with its status today; each opens its own dashboard
 * for the same dates. */
export function ByOrganisation({ stats, board }: { stats: Stats; board: BoardRow[] }) {
  const now = useNow();
  const { search } = useLocation();
  const rows = new Map(board.map((r) => [r.id, r]));
  const most = Math.max(1, ...stats.organisations.map((o) => o.totals.seconds));
  // The strip is today's (the board's hours and calls), so it shows only when the chosen date is today.
  const day = stats.granularity === "hour" && stats.includes_today;
  return (
    <section aria-labelledby="by-org-title" className="min-w-0 space-y-3">
      <h2 id="by-org-title" className="text-xl font-semibold tracking-[-0.01em]">
        By organisation
      </h2>
      {/* Phones: each organisation stacks, so nothing scrolls sideways. */}
      <ul aria-label="By organisation" className="divide-y divide-board-rule rounded-md border bg-card md:hidden">
        {stats.organisations.map(({ tenant_id, totals }) => {
          const row = rows.get(tenant_id);
          if (!row) return null;
          return (
            <li key={tenant_id} className="relative space-y-3 p-4">
              <div className="flex items-start justify-between gap-3">
                <IdentityPlate row={row} link={`/organisations/${row.id}${search}`} />
                <LocalClock zone={row.time_zone} now={now} className="shrink-0" />
              </div>
              <StatusWord row={row} now={now} inline />
              {day && (
                <DayStrip hours={row.hours_today} hoursSet={row.hours_set} callTimes={row.call_times_today}
                          zone={row.time_zone} now={now} />
              )}
              <p className="flex flex-wrap justify-between gap-x-4 gap-y-1 text-sm text-muted-foreground tabular-nums">
                <span>
                  <span className="text-base font-semibold text-foreground">{count(totals.calls)}</span>{" "}
                  {totals.calls === 1 ? "call" : "calls"} · {count(wholeMinutes(totals.seconds))} min
                </span>
                <span>
                  Last call <LastCall row={row} />
                </span>
              </p>
            </li>
          );
        })}
      </ul>
      <div className="hidden overflow-x-auto rounded-md border bg-card md:block">
        <Table aria-label="By organisation">
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Organisation</TableHead>
              <TableHead scope="col">Status</TableHead>
              <TableHead scope="col">Local time</TableHead>
              {day && (
                <TableHead scope="col" className="min-w-36">
                  Today, 00–24
                </TableHead>
              )}
              <TableHead scope="col" className="text-right">Calls</TableHead>
              <TableHead scope="col" className="text-right">Handled</TableHead>
              <TableHead scope="col" className="text-right">Hung up</TableHead>
              <TableHead scope="col" className="min-w-36">Minutes</TableHead>
              <TableHead scope="col" className="text-right">Avg call</TableHead>
              <TableHead scope="col" className="text-right">Live</TableHead>
              <TableHead scope="col" className="text-right">Last call</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {stats.organisations.map(({ tenant_id, totals }) => {
              const row = rows.get(tenant_id);
              if (!row) return null;
              return (
                <TableRow key={tenant_id} className="relative">
                  <TableCell className="py-3.5">
                    <IdentityPlate row={row} link={`/organisations/${row.id}${search}`} />
                  </TableCell>
                  <TableCell>
                    <StatusWord row={row} now={now} />
                  </TableCell>
                  <TableCell>
                    <LocalClock zone={row.time_zone} now={now} />
                  </TableCell>
                  {day && (
                    <TableCell>
                      <DayStrip hours={row.hours_today} hoursSet={row.hours_set} callTimes={row.call_times_today}
                                zone={row.time_zone} now={now} />
                    </TableCell>
                  )}
                  <TableCell className="text-right text-base font-semibold tabular-nums">{count(totals.calls)}</TableCell>
                  <TableCell className="text-right tabular-nums">{count(totals.handled)}</TableCell>
                  <TableCell className="text-right tabular-nums">{count(totals.abandoned)}</TableCell>
                  <TableCell>
                    <span className="flex items-center gap-2">
                      <span aria-hidden="true" className="h-2 flex-1 rounded-[2px] bg-muted">
                        <span className="block h-full rounded-[2px] bg-muted-foreground/70"
                              style={{ width: `${(totals.seconds / most) * 100}%` }} />
                      </span>
                      <span className="w-12 text-right tabular-nums">{count(wholeMinutes(totals.seconds))}</span>
                    </span>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{minutesSeconds(totals.average_seconds)}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {row.live_calls > 0 ? <span className="font-semibold text-tone-success-fg">{row.live_calls}</span> : 0}
                  </TableCell>
                  <TableCell className="text-right text-sm">
                    <LastCall row={row} />
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}
