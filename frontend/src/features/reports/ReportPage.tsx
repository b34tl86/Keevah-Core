// One report: its header, the filters as editable chips, then the cards, charts and tables the server sends. It prints
// as the PDF reads: light, without the app's chrome or the controls, with the server's chips as one line.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { BookmarkPlusIcon, FileQuestionIcon, InfoIcon, PrinterIcon } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { getActiveOrgId } from "@/auth/active-org";
import { useUser } from "@/auth/auth";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { EmptyState } from "@/components/common/states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { can } from "@/lib/capabilities";
import { catalogQuery, reportQuery } from "./api";
import { DownloadMenu } from "./DownloadMenu";
import { FilterChips } from "./FilterChips";
import { PRINT_PAGE, usePrintLightTheme } from "./print";
import { ReportBody } from "./ReportBody";
import { ReportHeader } from "./ReportHeader";
import { SaveTemplateDialog } from "./SaveTemplateDialog";
import { templatesQuery } from "./templates";
import { hasRows, isReportKey, REPORT_TITLES, type ReportKey } from "./types";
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
  const rows = hasRows(result);
  // Saving needs Build and save reports; the sharing choices come with the person's template list.
  const canBuild = can(user, "reports.build");
  const [saving, setSaving] = useState(false);
  const templates = useQuery({ ...templatesQuery(filters.tenant_id), enabled: canBuild });
  const acrossOrganisations = user.is_super_admin && filters.tenant_id === null && getActiveOrgId() === null;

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
            (rows || canDownload || canBuild) && (
              <div className="flex flex-wrap items-center gap-2 print:hidden">
                {rows && (
                  <Button variant="outline" onClick={() => window.print()}>
                    <PrinterIcon data-icon="inline-start" aria-hidden="true" />
                    Print
                  </Button>
                )}
                {canDownload && <DownloadMenu reportKey={reportKey} filters={filters} sort={view.sort} desc={view.desc} />}
                {canBuild && (
                  <Button variant="outline" onClick={() => setSaving(true)}>
                    <BookmarkPlusIcon data-icon="inline-start" aria-hidden="true" />
                    Save as template
                  </Button>
                )}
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
      {saving && (
        <SaveTemplateDialog
          mode="save"
          open
          onOpenChange={setSaving}
          tenantId={filters.tenant_id}
          draft={{ report_key: reportKey, filters: { ...filters, tenant_id: null }, sort: view.sort, desc: view.desc }}
          options={templates.data?.share_options ?? null}
          acrossOrganisations={acrossOrganisations}
        />
      )}
      <ReportBody
        reportKey={reportKey}
        query={report}
        view={view}
        onSort={setSort}
        onPageChange={setPage}
        onClear={clearAll}
        canDownload={canDownload}
      />
    </div>
  );
}
