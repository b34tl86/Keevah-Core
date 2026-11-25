// One report: its header, the filters as editable chips, then the cards, charts and tables the server sends.
import { useQuery } from "@tanstack/react-query";
import { FileQuestionIcon, InfoIcon, SearchXIcon } from "lucide-react";
import { Link, useParams } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { can } from "@/lib/capabilities";
import { catalogQuery, reportQuery } from "./api";
import { DownloadMenu } from "./DownloadMenu";
import { FilterChips } from "./FilterChips";
import { HeatmapGrid } from "./HeatmapGrid";
import { ReportCards } from "./ReportCards";
import { ReportHeader } from "./ReportHeader";
import { ReportTable } from "./ReportTable";
import { StackedBarsChart } from "./StackedBarsChart";
import { isReportKey, REPORT_TITLES, type ReportKey } from "./types";
import { useReportFilters } from "./useReportFilters";

export function ReportPage() {
  const key = useParams().key ?? "";
  if (!isReportKey(key)) {
    return (
      <EmptyState
        icon={FileQuestionIcon}
        title="There's no report called that"
        description="The link may be out of date. Choose one from the list."
        action={
          <Button asChild variant="outline">
            <Link to="/reports">All reports</Link>
          </Button>
        }
      />
    );
  }
  return <Report key={key} reportKey={key} />; // a new report starts afresh, never showing the last one's numbers
}

function Report({ reportKey }: { reportKey: ReportKey }) {
  const user = useUser();
  const { filters, view, request, setFilters, setPage, setSort, clearAll } = useReportFilters();
  const catalog = useQuery(catalogQuery(filters.tenant_id));
  const report = useQuery(reportQuery(reportKey, request));
  const result = report.data;
  useDocumentTitle(result?.title ?? REPORT_TITLES[reportKey]);
  // The member's export switch is in the catalogue: without it an export would 403, which the app reads as lost access.
  const canDownload = can(user, "reports.export") && catalog.data?.can_export === true;

  let body;
  if (report.isPending) {
    body = (
      <div aria-hidden="true" className="space-y-6">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-24 rounded-md" />)}
        </div>
        <Skeleton className="h-56 rounded-md" />
        <Skeleton className="h-72 rounded-md" />
      </div>
    );
  } else if (report.isError) {
    body = <ErrorState error={report.error} title="Couldn't load this report" onRetry={() => void report.refetch()} />;
  } else if (report.data.tables.every((table) => table.total_rows === 0)) {
    body = (
      <EmptyState
        icon={SearchXIcon}
        title="No calls match these filters"
        description="Try other dates, or clear the filters to start again."
        action={<Button variant="outline" onClick={clearAll}>Clear filters</Button>}
      />
    );
  } else {
    const data = report.data;
    const busy = report.isPlaceholderData;
    body = (
      <div aria-busy={busy} className={cn("space-y-6 transition-opacity", busy && "opacity-60")}>
        <ReportCards cards={data.cards} />
        {(data.bars || data.heatmap) && (
          <div className="grid gap-6 xl:grid-cols-2">
            {data.bars && <StackedBarsChart bars={data.bars} />}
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
              onSort={setSort}
              onPageChange={setPage}
              busy={busy}
            />
          ) : (
            <ReportTable key={table.key} table={table} zone={data.time_zone} />
          ),
        )}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {report.isPending ? (
        <div aria-hidden="true" className="space-y-2">
          <Skeleton className="h-4 w-16" />
          <Skeleton className="h-9 w-72 max-w-full" />
          <Skeleton className="h-4 w-96 max-w-full" />
        </div>
      ) : (
        <ReportHeader
          reportKey={reportKey}
          result={result}
          actions={canDownload ? <DownloadMenu reportKey={reportKey} filters={filters} /> : undefined}
        />
      )}
      {catalog.isPending ? (
        <div aria-hidden="true" className="flex flex-wrap gap-2">
          {Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-7 w-32 rounded-full" />)}
        </div>
      ) : (
        <FilterChips filters={filters} catalog={catalog.data} onChange={setFilters} />
      )}
      {result?.truncated && (
        <Alert>
          <InfoIcon aria-hidden="true" />
          <AlertDescription>Downloads stop at 50,000 rows. Narrow the dates or filters to get every row.</AlertDescription>
        </Alert>
      )}
      {body}
    </div>
  );
}
