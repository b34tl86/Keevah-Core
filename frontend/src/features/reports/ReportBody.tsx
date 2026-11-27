// What a report shows below its header: the loading skeleton, the error, the empty state, or the cards, charts and
// tables the server sends. Shared by a ready-made report and a saved template.
import type { UseQueryResult } from "@tanstack/react-query";
import { SearchXIcon } from "lucide-react";
import { cn } from "cn";
import { ErrorState, EmptyState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { HeatmapGrid } from "./HeatmapGrid";
import { ReportCards } from "./ReportCards";
import { ReportTable } from "./ReportTable";
import { StackedBarsChart } from "./StackedBarsChart";
import { hasRows, type ReportKey, type ReportResult } from "./types";
import type { ReportView } from "./useReportFilters";

/** What a report's bar chart says with no bars, where tries can make rows without a bar (Put through's). */
const BARS_EMPTY: Partial<Record<ReportKey, string>> = { put_through: "Nobody was put through in these dates." };

export function ReportBody({ reportKey, query, view, onSort, onPageChange, onClear, canDownload }: {
  reportKey: ReportKey;
  query: UseQueryResult<ReportResult>;
  view: ReportView;
  onSort: (key: string) => void;
  onPageChange: (page: number) => void;
  /** Clear filters, shown with no rows. Left out where the filters can't be changed here. */
  onClear?: () => void;
  canDownload: boolean;
}) {
  if (query.isPending) {
    return (
      <div aria-hidden="true" className="space-y-6">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-24 rounded-md" />)}
        </div>
        <Skeleton className="h-56 rounded-md" />
        <Skeleton className="h-72 rounded-md" />
      </div>
    );
  }
  if (query.isError) {
    return <ErrorState error={query.error} title="Couldn't load this report" onRetry={() => void query.refetch()} />;
  }
  if (!hasRows(query.data)) {
    return (
      <EmptyState
        icon={SearchXIcon}
        title="No calls match these filters"
        description={onClear ? "Try other dates, or clear the filters to start again." : "Nothing matches this template's filters in these dates."}
        action={onClear && <Button variant="outline" className="print:hidden" onClick={onClear}>Clear filters</Button>}
      />
    );
  }
  const data = query.data;
  const busy = query.isPlaceholderData;
  return (
    <div aria-busy={busy} className={cn("space-y-6 transition-opacity", busy && "opacity-60")}>
      <div className="break-inside-avoid">
        <ReportCards cards={data.cards} />
      </div>
      {(data.bars || data.heatmap) && (
        <div className="grid gap-6 xl:grid-cols-2">
          {data.bars && <StackedBarsChart bars={data.bars} empty={BARS_EMPTY[reportKey]} />}
          {data.heatmap && <HeatmapGrid heatmap={data.heatmap} />}
        </div>
      )}
      {data.tables.map((table, i) =>
        i === 0 ? (
          <ReportTable
            key={table.key}
            table={table}
            zone={data.time_zone}
            sort={view.sort}
            desc={view.desc}
            onSort={onSort}
            onPageChange={onPageChange}
            busy={busy}
            canDownload={canDownload}
          />
        ) : (
          <ReportTable key={table.key} table={table} zone={data.time_zone} canDownload={canDownload} />
        ),
      )}
    </div>
  );
}
