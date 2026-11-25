// One report: its header, the filters as editable chips, then the cards, charts and tables the server sends. It prints
// as the PDF reads: light, without the app's chrome or the controls, with the server's chips as one line.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { FileQuestionIcon, InfoIcon, PrinterIcon, SearchXIcon } from "lucide-react";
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
import { PRINT_PAGE, usePrintLightTheme } from "./print";
import { ReportCards } from "./ReportCards";
import { ReportHeader } from "./ReportHeader";
import { ReportTable } from "./ReportTable";
import { StackedBarsChart } from "./StackedBarsChart";
import { isReportKey, REPORT_TITLES, type ReportKey } from "./types";
import { useReportFilters } from "./useReportFilters";

/** What a report's bar chart says with no bars, where tries can make rows without a bar (Put through's). */
const BARS_EMPTY: Partial<Record<ReportKey, string>> = { put_through: "Nobody was put through in these dates." };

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
  // Kept through an operator's change of organisation, so the chips stay mounted (with their editor open and focus in
  // it) while the new organisation's options load; the old organisation's options are never offered meanwhile.
  const catalog = useQuery({ ...catalogQuery(filters.tenant_id), placeholderData: keepPreviousData });
  const options = catalog.isPlaceholderData ? undefined : catalog.data;
  const report = useQuery(reportQuery(reportKey, request));
  const result = report.data;
  useDocumentTitle(result?.title ?? REPORT_TITLES[reportKey]);
  usePrintLightTheme();
  // The member's export switch is in the catalogue: without it an export would 403, which the app reads as lost access.
  const canDownload = can(user, "reports.export") && options?.can_export === true;
  const hasRows = result?.tables.some((table) => table.total_rows > 0) ?? false;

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
  } else if (!hasRows) {
    body = (
      <EmptyState
        icon={SearchXIcon}
        title="No calls match these filters"
        description="Try other dates, or clear the filters to start again."
        action={<Button variant="outline" className="print:hidden" onClick={clearAll}>Clear filters</Button>}
      />
    );
  } else {
    const data = report.data;
    const busy = report.isPlaceholderData;
    body = (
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
              onSort={setSort}
              onPageChange={setPage}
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

  return (
    // .report-print: the print rules in index.css apply only inside a report.
    <div className="report-print space-y-6">
      <style>{PRINT_PAGE}</style>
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
          actions={
            (hasRows || canDownload) && (
              <div className="flex flex-wrap items-center gap-2 print:hidden">
                {hasRows && (
                  <Button variant="outline" onClick={() => window.print()}>
                    <PrinterIcon data-icon="inline-start" aria-hidden="true" />
                    Print
                  </Button>
                )}
                {canDownload && <DownloadMenu reportKey={reportKey} filters={filters} sort={view.sort} desc={view.desc} />}
              </div>
            )
          }
        />
      )}
      {catalog.isPending ? (
        // Only before the first catalogue arrives: a later one (another organisation's) loads behind the chips.
        <div aria-hidden="true" className="flex flex-wrap gap-2">
          {Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-7 w-32 rounded-full" />)}
        </div>
      ) : (
        <div className="space-y-2">
          <FilterChips filters={filters} catalog={options} onChange={setFilters} />
          {catalog.isError && (
            <p role="alert" className="flex flex-wrap items-center gap-x-1 text-sm text-destructive print:hidden">
              Couldn't load the filter options.
              <Button type="button" variant="link" size="sm" className="h-auto p-0" onClick={() => void catalog.refetch()}>
                Try again
              </Button>
            </p>
          )}
        </div>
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
