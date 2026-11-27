// One report: its header, the filters as editable chips, then the cards, charts and tables the server sends. It prints
// as the PDF reads: light, without the app's chrome or the controls, with the server's chips as one line.
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { BookmarkPlusIcon, FileQuestionIcon, PrinterIcon } from "lucide-react";
import { useCallback, useId, useMemo, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";
import { getActiveOrgId } from "@/auth/active-org";
import { useUser } from "@/auth/auth";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { EmptyState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { FieldError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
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
import { TruncatedNotice } from "./TruncatedNotice";
import { hasRows, isReportKey, REPORT_TITLES, type ReportFilters, type ReportKey } from "./types";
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
  const { filters: fromAddress, view, request: asked, setFilters, setPage, setSort, clearAll } = useReportFilters();
  // A pasted list of caller numbers is for this run only: held here, never in the address (or saved), and gone when
  // the page or the report changes, as Report remounts on its key.
  const [numberList, setNumberList] = useState<string[]>([]);
  const filters = useMemo<ReportFilters>(() => ({ ...fromAddress, number_list: numberList }), [fromAddress, numberList]);
  const request = useMemo(() => ({ ...asked, filters }), [asked, filters]);
  const changeFilters = useCallback((partial: Partial<ReportFilters>) => {
    const { number_list: list, ...rest } = partial;
    if (list !== undefined) setNumberList(list);
    setFilters(rest); // back to page 1, even when only the list changed
  }, [setFilters]);
  const clearFilters = useCallback(() => {
    setNumberList([]);
    clearAll();
  }, [clearAll]);
  // Caller history is about one caller: until a number is entered there's nothing to ask for.
  const needsNumber = reportKey === "caller_history" && !filters.caller_number;
  // Kept through an operator's change of organisation, so the chips stay mounted (with their editor open and focus in
  // it) while the new organisation's options load; the old organisation's options are never offered meanwhile.
  const catalog = useQuery({ ...catalogQuery(filters.tenant_id), placeholderData: keepPreviousData });
  const options = catalog.isPlaceholderData ? undefined : catalog.data;
  const report = useQuery({ ...reportQuery(reportKey, request), enabled: !needsNumber });
  const result = needsNumber ? undefined : report.data;
  const preparing = result?.preparing === true;
  useDocumentTitle(result?.title ?? REPORT_TITLES[reportKey]);
  usePrintLightTheme();
  // The member's export switch is in the catalogue: without it an export would 403, which the app reads as lost access.
  const canDownload = can(user, "reports.export") && options?.can_export === true && !preparing && !needsNumber;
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
      {report.isPending && !needsNumber ? (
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
          <FilterChips reportKey={reportKey} filters={filters} catalog={options} onChange={changeFilters} />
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
      {result?.truncated && <TruncatedNotice />}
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
      {needsNumber ? (
        <CallerHistoryStart onShow={(caller_number) => changeFilters({ caller_number, caller_match: "exact" })} />
      ) : (
        <ReportBody
          reportKey={reportKey}
          query={report}
          view={view}
          onSort={setSort}
          onPageChange={setPage}
          onClear={clearFilters}
          canDownload={canDownload}
        />
      )}
    </div>
  );
}

/** Caller history's start: whose calls to show. Nothing is asked of the server until a number is entered. */
function CallerHistoryStart({ onShow }: { onShow: (number: string) => void }) {
  const id = useId();
  const [number, setNumber] = useState("");
  const [error, setError] = useState<string | null>(null);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const value = number.trim();
    if (!value) return setError("Enter the caller's phone number.");
    onShow(value);
  };
  return (
    <form noValidate onSubmit={submit} className="grid max-w-sm gap-3 print:hidden">
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-number`}>Caller number</Label>
        <Input
          id={`${id}-number`}
          value={number}
          maxLength={64}
          inputMode="tel"
          autoComplete="off"
          aria-invalid={!!error}
          aria-describedby={error ? `${id}-error` : undefined}
          onChange={(e) => {
            setNumber(e.target.value);
            setError(null);
          }}
        />
        {error && <FieldError id={`${id}-error`} className="text-xs">{error}</FieldError>}
      </div>
      <Button type="submit" className="justify-self-start">Show calls</Button>
    </form>
  );
}
