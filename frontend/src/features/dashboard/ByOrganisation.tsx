import { useMemo } from "react";
import { Link, useLocation } from "react-router";
import { cn } from "cn";
import type { BoardRow } from "@/features/board/api";
import { DayStrip } from "@/features/board/DayStrip";
import { IdentityPlate, LastCall, LocalClock, OrgPlate, StatusWord } from "@/features/board/parts";
import { SortableHead } from "@/features/users/table-parts";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { NativeSelect } from "@/components/ui/native-select";
import { useIsMobile } from "@/hooks/use-mobile";
import { useNow } from "@/hooks/use-now";
import { useTableControls } from "@/hooks/use-table-controls";
import type { OrgStats, Stats } from "./api";
import { count, minutesSeconds, wholeMinutes } from "./figures";
import { SectionHead } from "./SectionHead";

/** An organisation's numbers for the chosen dates, with its row on the board (status, clock, today). */
type OrgRow = OrgStats & { row: BoardRow };

type SortKey = "calls" | "handled" | "abandoned" | "seconds" | "average_seconds" | "after_hours" | "messages";

/** The columns that sort, and how the note under the heading reads each way. */
const SORTS: Record<SortKey, { noun: string; most: string; least: string }> = {
  calls: { noun: "calls", most: "most first", least: "fewest first" },
  handled: { noun: "calls handled", most: "most first", least: "fewest first" },
  abandoned: { noun: "hung up", most: "most first", least: "fewest first" },
  seconds: { noun: "minutes", most: "most first", least: "fewest first" },
  average_seconds: { noun: "average call", most: "longest first", least: "shortest first" },
  after_hours: { noun: "after hours", most: "most first", least: "fewest first" },
  messages: { noun: "messages", most: "most first", least: "fewest first" },
};

// Module-level so useTableControls' memo isn't invalidated every render.
const sorters: Record<SortKey, (r: OrgRow) => number | null> = {
  calls: (r) => r.totals.calls,
  handled: (r) => r.totals.handled,
  abandoned: (r) => r.totals.abandoned,
  seconds: (r) => r.totals.seconds,
  average_seconds: (r) => r.totals.average_seconds,
  // No opening hours: nothing to rank, so last either way.
  after_hours: (r) => r.after_hours,
  messages: (r) => r.messages,
};
const noSearch = () => "";

/** A head label that may break onto two lines inside the 40px strip. */
const WRAP = "whitespace-normal leading-tight";
const SORT_WRAP = "[&>button]:h-auto [&>button]:min-h-7 [&>button]:py-1 [&>button]:whitespace-normal [&>button]:leading-tight";

const plural = (n: number, one: string, many: string) => `${count(n)} ${n === 1 ? one : many}`;

/**
 * Every organisation for the chosen dates with its status today, busiest first; every number sorts. Each
 * opens its own dashboard for the same dates. On phones each organisation is a stacked item in the same order.
 */
export function ByOrganisation({ stats, board }: { stats: Stats; board: BoardRow[] }) {
  const now = useNow();
  const isMobile = useIsMobile();
  const { search } = useLocation();
  const rows = useMemo(() => {
    const byId = new Map(board.map((r) => [r.id, r]));
    return stats.organisations.flatMap((o) => {
      const row = byId.get(o.tenant_id);
      return row ? [{ ...o, row }] : [];
    });
  }, [stats.organisations, board]);
  const table = useTableControls<OrgRow, SortKey>({
    rows,
    searchText: noSearch,
    sorters,
    initialSort: { key: "calls", direction: "desc" },
    firstDirection: "desc",
  });
  const most = Math.max(1, ...rows.map((o) => o.totals.seconds));
  // The strip is today's (the board's hours and calls), so it shows only when the chosen date is today.
  const day = stats.granularity === "hour" && stats.includes_today;
  const sorted = SORTS[table.sort.key];
  const note = (
    <>
      sorted by {sorted.noun}, {table.sort.direction === "desc" ? sorted.most : sorted.least}
      {/* Phones have no headings: their list follows the table's order. */}
      <span className="hidden md:inline"> · select a heading to sort</span>
    </>
  );

  // Fourteen columns share the width, so this table's labels are allowed to wrap ("After / hours") when it is
  // squeezed, and only the sorted column shows its arrow; the note says how to sort.
  const head = (key: SortKey, label: string, className = "text-right [&>button]:-mr-2.5 [&>button]:text-right") => (
    <SortableHead
      sort={table.ariaSort(key)}
      onSort={() => table.toggleSort(key)}
      className={cn(WRAP, SORT_WRAP, "[&[aria-sort=none]_svg]:hidden", className)}
    >
      {label}
    </SortableHead>
  );

  if (isMobile) {
    // Phones: one row per organisation, in the sort order the menu above sets.
    return (
      <section aria-labelledby="by-org-title" className="min-w-0 space-y-3">
        <SectionHead id="by-org-title" title="By organisation" note={note} />
        <NativeSelect
          aria-label="Sort organisations by"
          className="h-11 text-base"
          value={table.sort.key}
          onChange={(e) => table.toggleSort(e.target.value as SortKey)}
        >
          {(Object.keys(SORTS) as SortKey[]).map((key) => (
            <option key={key} value={key}>
              {SORTS[key].noun[0]!.toUpperCase() + SORTS[key].noun.slice(1)}
            </option>
          ))}
        </NativeSelect>
        <ul aria-label="By organisation" className="divide-y divide-board-rule rounded-md border bg-card">
          {table.visible.map(({ tenant_id, totals, row }) => (
            <li key={tenant_id} className="relative flex min-h-14 items-center gap-3 px-4 py-2">
              <div className="min-w-0 flex-1">
                <Link
                  to={`/organisations/${row.id}${search}`}
                  className="block text-foreground no-underline after:absolute after:inset-0"
                >
                  <OrgPlate row={row} />
                </Link>
                <p className="truncate text-sm text-muted-foreground tabular-nums">
                  {count(totals.calls)} {totals.calls === 1 ? "call" : "calls"} · {count(totals.handled)} handled
                </p>
              </div>
              <StatusWord row={row} now={now} />
            </li>
          ))}
        </ul>
      </section>
    );
  }

  return (
    <section aria-labelledby="by-org-title" className="min-w-0 space-y-3">
      <SectionHead id="by-org-title" title="By organisation" note={note} />
      {/* Phones: each organisation stacks, so nothing scrolls sideways. */}
      <ul aria-label="By organisation" className="divide-y divide-board-rule rounded-md border bg-card md:hidden">
        {table.visible.map(({ tenant_id, totals, after_hours, messages, row }) => (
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
                {totals.calls === 1 ? "call" : "calls"} · {count(wholeMinutes(totals.seconds))} min ·{" "}
                {plural(messages, "message", "messages")}
                {after_hours !== null && ` · ${count(after_hours)} after hours`}
              </span>
              <span>
                Last call <LastCall row={row} />
              </span>
            </p>
          </li>
        ))}
      </ul>
      {/* Contained inline, so a table wider than the column scrolls in its box instead of widening the page. */}
      <div className="hidden overflow-x-auto rounded-md border bg-card [contain:inline-size] md:block">
        <Table aria-label="By organisation">
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Organisation</TableHead>
              <TableHead scope="col">Status</TableHead>
              <TableHead scope="col" className={WRAP}>Local time</TableHead>
              {day && (
                <TableHead scope="col" className={cn(WRAP, "min-w-36")}>
                  Today, 00–24
                </TableHead>
              )}
              {head("calls", "Calls")}
              {head("handled", "Handled")}
              {head("abandoned", "Hung up")}
              {head("seconds", "Minutes", "min-w-28")}
              {head("average_seconds", "Avg call")}
              {head("after_hours", "After hours")}
              {head("messages", "Messages")}
              <TableHead scope="col" className="text-right">Live</TableHead>
              <TableHead scope="col" className={cn(WRAP, "text-right")}>Last call</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {table.visible.map(({ tenant_id, totals, after_hours, messages, row }) => (
              <TableRow key={tenant_id} className="relative">
                <TableCell className="py-3.5">
                  <IdentityPlate row={row} link={`/organisations/${row.id}${search}`} />
                </TableCell>
                {/* The remark ("reopens tomorrow at 08:30") wraps under the word rather than widening the table. */}
                <TableCell className="min-w-36 whitespace-normal">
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
                  {after_hours === null ? (
                    <>
                      <span aria-hidden="true" className="text-muted-foreground">—</span>
                      <span className="sr-only">No opening hours set</span>
                    </>
                  ) : (
                    count(after_hours)
                  )}
                </TableCell>
                <TableCell className="text-right tabular-nums">{count(messages)}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {row.live_calls > 0 ? <span className="font-semibold text-tone-success-fg">{row.live_calls}</span> : 0}
                </TableCell>
                <TableCell className="text-right text-sm">
                  <LastCall row={row} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}
