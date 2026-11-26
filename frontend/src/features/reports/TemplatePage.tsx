// A saved template, opened at /reports/t/:id. It runs in the viewer's own access, in the template's saved order until
// the viewer sorts. Those who may change it edit its filters as chips and save; everyone else reads them as pills.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CopyIcon, FileQuestionIcon, InfoIcon, PrinterIcon, Share2Icon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { toast } from "sonner";
import { useUser } from "@/auth/auth";
import { useConfirm } from "@/components/common/confirm";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { can } from "@/lib/capabilities";
import { errorMessage, isStatus } from "@/lib/errors";
import { catalogQuery } from "./api";
import { DownloadMenu } from "./DownloadMenu";
import { FilterChips } from "./FilterChips";
import { PRINT_PAGE, usePrintLightTheme } from "./print";
import { ReportBody } from "./ReportBody";
import { ReportHeader } from "./ReportHeader";
import { SaveTemplateDialog } from "./SaveTemplateDialog";
import {
  changeTemplate, deleteTemplate, templateKeys, templateQuery, templateRunQuery, templatesQuery, type ReportTemplate, type TemplateRunRequest,
} from "./templates";
import { hasRows, type ReportFilters } from "./types";
import { DEFAULT_FILTERS, parseReportFilters, REPORT_PAGE_SIZE, type ReportView } from "./useReportFilters";

function Gone() {
  return (
    <EmptyState
      icon={FileQuestionIcon}
      title="This template isn't here any more"
      description="It may have been deleted, or it's no longer shared with you."
      action={
        <Button asChild variant="outline">
          <Link to="/reports">All reports</Link>
        </Button>
      }
    />
  );
}

export function TemplatePage() {
  const raw = useParams().id ?? "";
  if (!/^\d{1,9}$/.test(raw)) return <Gone />;
  return <Template key={raw} id={Number(raw)} />; // another template starts afresh, never showing the last one's numbers
}

function Template({ id }: { id: number }) {
  const user = useUser();
  const navigate = useNavigate();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  // Only an operator names the organisation; everyone else's requests go to their own.
  const tenantId = parseReportFilters(params, { canFilterTenant: user.is_super_admin, departments: null }).tenant_id;

  const found = useQuery(templateQuery(id, tenantId));
  const template = found.data;
  const catalog = useQuery({ ...catalogQuery(tenantId), placeholderData: keepPreviousData });
  const options = catalog.isPlaceholderData ? undefined : catalog.data;

  // Page and order the viewer chose; until they do, the template's own order.
  const [chosen, setChosen] = useState<ReportView | null>(null);
  const view: ReportView = chosen ?? { page: 1, sort: template?.sort ?? null, desc: template?.desc ?? true };
  const [edited, setEdited] = useState<ReportFilters | null>(null);
  const [notice, setNotice] = useState(""); // "Saved" or "Sharing saved", said in the page's status line
  const [dialog, setDialog] = useState<"share" | "clone" | null>(null);

  const problem = template?.problem ?? null;
  const runnable = template !== undefined && problem === null && template.filters !== null;
  const req: TemplateRunRequest = {
    ...(edited ? { filters: edited } : {}),
    page: view.page,
    page_size: REPORT_PAGE_SIZE,
    sort: view.sort,
    desc: view.desc,
  };
  const run = useQuery({ ...templateRunQuery(id, req, tenantId), enabled: runnable });
  const result = run.data;

  const canManage = template?.can_manage === true;
  const canDownload = can(user, "reports.export") && options?.can_export === true;
  const canClone = can(user, "reports.build"); // a clone is a new saved template
  // The sharing choices come with the list; none (an operator across all organisations, or no Share) means no Share.
  const sharing = useQuery({ ...templatesQuery(tenantId), enabled: canManage }).data?.share_options ?? null;
  useDocumentTitle(template?.name ?? "Template");
  usePrintLightTheme();

  const save = useMutation({
    mutationFn: (current: ReportTemplate) =>
      changeTemplate(id, { version: current.version, filters: edited ?? undefined, sort: view.sort, desc: view.desc }, tenantId),
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      queryClient.setQueryData(templateKeys.one(id, tenantId), next);
      void queryClient.invalidateQueries({ queryKey: templateKeys.all });
      setEdited(null);
      setNotice("Saved");
    },
  });
  const remove = useMutation({
    mutationFn: () => deleteTemplate(id, tenantId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: templateKeys.all });
      toast.success("Template deleted");
      void navigate("/reports");
    },
  });

  // Gone for good: deleted, or no longer shared (the template's own 404, or a run's when it went mid-session).
  if (isStatus(found.error, 404) || isStatus(run.error, 404)) return <Gone />;
  if (found.isError && !template) {
    return <ErrorState error={found.error} title="Couldn't load this template" onRetry={() => void found.refetch()} />;
  }
  if (!template) {
    return (
      <div aria-hidden="true" className="space-y-2">
        <Skeleton className="h-4 w-16" />
        <Skeleton className="h-9 w-72 max-w-full" />
        <Skeleton className="h-4 w-96 max-w-full" />
      </div>
    );
  }

  const change = (next: ReportFilters) => {
    setEdited(next);
    setNotice("");
    save.reset();
    setChosen((now) => (now ? { ...now, page: 1 } : now));
  };
  const onDelete = async () => {
    const shared = template.shares !== null && (template.shares.roles.length > 0 || template.shares.departments.length > 0);
    const ok = await confirm({
      title: `Delete "${template.name}"?`,
      description: shared ? "People it is shared with will lose it too. This can't be undone." : "This can't be undone.",
      confirmLabel: "Delete template",
      destructive: true,
    });
    if (ok) remove.mutate();
  };
  const editable = canManage && template.filters !== null;
  const rows = hasRows(result);

  return (
    <div className="report-print space-y-6">
      <style>{PRINT_PAGE}</style>
      <ReportHeader
        reportKey={template.report_key}
        result={result}
        title={template.name}
        subtitle={template.report_title}
        actions={
          (rows || canDownload || canManage || canClone) && (
            <div className="flex flex-wrap items-center gap-2 print:hidden">
              {rows && (
                <Button variant="outline" onClick={() => window.print()}>
                  <PrinterIcon data-icon="inline-start" aria-hidden="true" />
                  Print
                </Button>
              )}
              {/* A download is the saved template, so it waits while there are unsaved changes. */}
              {canDownload && runnable && edited === null && (
                <DownloadMenu templateId={id} tenantId={tenantId} sort={view.sort} desc={view.desc} />
              )}
              {canManage && sharing !== null && (
                <Button variant="outline" onClick={() => setDialog("share")}>
                  <Share2Icon data-icon="inline-start" aria-hidden="true" />
                  Share…
                </Button>
              )}
              {canClone && (
                <Button variant="outline" onClick={() => setDialog("clone")}>
                  <CopyIcon data-icon="inline-start" aria-hidden="true" />
                  Clone…
                </Button>
              )}
              {canManage && (
                <Button variant="outline" disabled={remove.isPending} onClick={() => void onDelete()}>
                  <Trash2Icon data-icon="inline-start" aria-hidden="true" />
                  Delete
                </Button>
              )}
            </div>
          )
        }
      />
      {!editable && <p role="status" className="text-sm text-muted-foreground print:hidden">{notice}</p>}
      {dialog === "share" && sharing !== null && (
        <SaveTemplateDialog
          mode="share"
          open
          onOpenChange={(next) => setDialog(next ? "share" : null)}
          tenantId={tenantId}
          template={template}
          options={sharing}
          onShared={() => setNotice("Sharing saved")}
        />
      )}
      {dialog === "clone" && (
        <SaveTemplateDialog mode="clone" open onOpenChange={(next) => setDialog(next ? "clone" : null)} tenantId={tenantId} template={template} />
      )}
      {problem !== null && (
        <Alert variant="destructive">
          <InfoIcon aria-hidden="true" />
          <AlertDescription>
            {problem}
            {editable && <span className="mt-1 block">Change its departments and save it.</span>}
          </AlertDescription>
        </Alert>
      )}
      {template.filters !== null &&
        (editable ? (
          <div className="space-y-2">
            <FilterChips
              filters={edited ?? template.filters}
              catalog={options}
              onChange={(partial) => change({ ...(edited ?? template.filters ?? DEFAULT_FILTERS), ...partial })}
            />
            {catalog.isError && <p role="alert" className="text-sm text-destructive print:hidden">Couldn't load the filter options.</p>}
            <div className="flex flex-wrap items-center gap-3 print:hidden">
              {edited !== null && (
                <Button disabled={save.isPending} onClick={() => save.mutate(template)}>
                  Save changes
                </Button>
              )}
              <p role="status" className="text-sm text-muted-foreground">{notice}</p>
              {isStatus(save.error, 409) ? (
                <p className="flex flex-wrap items-center gap-x-1 text-sm text-destructive">
                  {errorMessage(save.error)}
                  <Button
                    type="button"
                    variant="link"
                    size="sm"
                    className="h-auto p-0"
                    onClick={() => {
                      setEdited(null);
                      save.reset();
                      void found.refetch();
                    }}
                  >
                    Reload
                  </Button>
                </p>
              ) : (
                save.isError && <p role="alert" className="text-sm text-destructive">{errorMessage(save.error)}</p>
              )}
            </div>
          </div>
        ) : (
          result && (
            <div className="space-y-2 print:hidden">
              <ul aria-label="Filters" className="flex min-w-0 flex-wrap gap-2">
                {result.chips.map((chip) => (
                  <li key={chip} className="rounded-full border bg-card px-3 py-1 text-sm">{chip}</li>
                ))}
              </ul>
              <p className="text-sm text-muted-foreground">Clone this template to change its filters.</p>
            </div>
          )
        ))}
      {result?.truncated && (
        <Alert>
          <InfoIcon aria-hidden="true" />
          <AlertDescription>Downloads stop at 50,000 rows. Narrow the dates or filters to get every row.</AlertDescription>
        </Alert>
      )}
      {runnable && (
        <ReportBody
          reportKey={template.report_key}
          query={run}
          view={view}
          onSort={(key) => setChosen({ page: 1, sort: key, desc: key === view.sort ? !view.desc : true })}
          onPageChange={(page) => setChosen({ ...view, page: Math.max(1, Math.floor(page)) })}
          onClear={editable ? () => change({ ...DEFAULT_FILTERS }) : undefined}
          canDownload={canDownload && edited === null}
        />
      )}
    </div>
  );
}
