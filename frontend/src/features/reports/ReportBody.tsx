// What a report shows below its header: the loading skeleton, the error, the empty state, or the cards, charts and
// tables the server sends. Shared by a ready-made report and a saved template.
import type { UseQueryResult } from "@tanstack/react-query";
import { LoaderIcon, SearchXIcon } from "lucide-react";
import { cn } from "cn";
import { ErrorState, EmptyState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { Skeleton } from "@/components/ui/skeleton";
import { HeatmapGrid } from "./HeatmapGrid";
import { LineChart } from "./LineChart";
import { printPage } from "./print";
import { ReportCards } from "./ReportCards";
import { ReportTable } from "./ReportTable";
import { StackedBarsChart } from "./StackedBarsChart";
import { TruncatedNotice } from "./TruncatedNotice";
import { hasRows, type ReportKey, type ReportResult } from "./types";
import type { ReportView } from "./useReportFilters";

/** What a report's bar chart says with no bars, where tries can make rows without a bar (Put through's). */
const BARS_EMPTY: Partial<Record<ReportKey, string>> = { put_through: "Nobody was put through in these dates." };

/** What an empty report says, where "No calls match these filters" would mislead. */
const EMPTY_TITLES: Partial<Record<ReportKey, string>> = {
  top_callers: "No caller rang more than once in these dates",
  spam_and_blocked: "No blocked calls or likely spam in these dates",
  staff_dial_out: "Nobody dialled out in these dates",
  caller_history: "No calls from this number in these dates",
};

/** The server is still reading the caller numbers on older calls (result.preparing): no figures yet. The query asks
 *  again every 15 seconds (refetchWhilePreparing). */
function Preparing() {
  return (
    <Empty className="py-12">
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <LoaderIcon aria-hidden="true" />
        </EmptyMedia>
        <EmptyTitle role="heading" aria-level={2}>Preparing caller numbers…</EmptyTitle>
        <EmptyDescription>
          Keevah is reading the caller numbers on older calls. This report appears once that's done.
        </EmptyDescription>
      </EmptyHeader>
    </Empty>
  );
}

/**
 * The report's body, and its printed page (A4 landscape, or a custom report's own paper). A download limit is said
 * above the figures: a custom report's own (download_limit) where a table has more rows than it, else the general one.
 */
export function ReportBody(props: ReportBodyProps) {
  return (
    <>
      <style>{printPage(props.query.data?.page)}</style>
      <Body {...props} />
    </>
  );
}

interface ReportBodyProps {
  reportKey: ReportKey | "custom";
  query: UseQueryResult<ReportResult>;
  view: ReportView;
  onSort: (key: string) => void;
  onPageChange: (page: number) => void;
  /** Clear filters, shown with no rows. Left out where the filters can't be changed here. */
  onClear?: () => void;
  canDownload: boolean;
}

function Body({ reportKey, query, view, onSort, onPageChange, onClear, canDownload }: ReportBodyProps) {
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
  if (query.data.preparing) return <Preparing />;
  if (!hasRows(query.data)) {
    return (
      <EmptyState
        icon={SearchXIcon}
        title={(reportKey !== "custom" && EMPTY_TITLES[reportKey]) || "No calls match these filters"}
        description={onClear ? "Try other dates, or clear the filters to start again." : "Nothing matches this template's filters in these dates."}
        action={onClear && <Button variant="outline" className="print:hidden" onClick={onClear}>Clear filters</Button>}
      />
    );
  }
  const data = query.data;
  const busy = query.isPlaceholderData;
  const limit = data.download_limit;
  const limited = limit !== null && data.tables.some((table) => table.total_rows > limit);
  return (
    <div aria-busy={busy} className={cn("space-y-6 transition-opacity", busy && "opacity-60")}>
      {limited ? <TruncatedNotice downloadLimit={limit} /> : data.truncated && <TruncatedNotice />}
      <div className="break-inside-avoid">
        <ReportCards cards={data.cards} />
      </div>
      {(data.bars || data.heatmap || data.line) && (
        <div className="grid gap-6 xl:grid-cols-2">
          {data.bars && <StackedBarsChart bars={data.bars} empty={reportKey === "custom" ? undefined : BARS_EMPTY[reportKey]} />}
          {data.heatmap && <HeatmapGrid heatmap={data.heatmap} />}
          {/* Its table's first head is the group's name, as the summary table's first column has it ("Day"). The only
              chart of a custom report, it takes both columns, as wide as the table below. */}
          {data.line && (
            <LineChart chart={data.line} groupName={data.tables[0]?.columns[0]?.label ?? "Group"} className="xl:col-span-2" />
          )}
        </div>
      )}
      {data.tables.map((table, i) =>
        i === 0 ? (
          <ReportTable
            key={table.key}
            table={table}
            zone={data.time_zone}
            formats={data.formats}
            sort={view.sort}
            desc={view.desc}
            onSort={onSort}
            onPageChange={onPageChange}
            busy={busy}
            canDownload={canDownload}
          />
        ) : (
          <ReportTable key={table.key} table={table} zone={data.time_zone} formats={data.formats} canDownload={canDownload} />
        ),
      )}
    </div>
  );
}
