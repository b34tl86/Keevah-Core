// A saved template, opened at /reports/t/:id. It runs in the viewer's own access, in the template's saved order until
// the viewer sorts. Those who may change it edit its filters as chips and save; everyone else reads them as pills.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CopyIcon, FileQuestionIcon, InfoIcon, MailIcon, PencilIcon, PrinterIcon, Share2Icon } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { setActiveOrgId } from "@/auth/active-org";
import { ME_KEY, useUser } from "@/auth/auth";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { can } from "@/lib/capabilities";
import { errorMessage, isStatus } from "@/lib/errors";
import { catalogQuery } from "./api";
import { DeleteTemplate } from "./DeleteTemplate";
import { DownloadMenu } from "./DownloadMenu";
import { FilterChips } from "./FilterChips";
import { usePrintLightTheme } from "./print";
import { ReportBody } from "./ReportBody";
import { ReportHeader } from "./ReportHeader";
import { SaveTemplateDialog } from "./SaveTemplateDialog";
import { ScheduleDialog } from "./schedules/ScheduleDialog";
import { SchedulesSection } from "./schedules/SchedulesSection";
import {
  changeTemplate, STALE_DEFINITION, templateEditHref, templateKeys, templateQuery, templateRunQuery, templatesQuery, type ReportTemplate,
  type TemplateRunRequest,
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
  return <InOrganisation key={raw} id={Number(raw)} />; // another template starts afresh, never showing the last one's numbers
}

/**
 * A link from a report email names the organisation (tenant_id). A member who belongs to it is switched to it, here,
 * before anything loads; one who doesn't is told the template isn't here. An operator names it per page (below).
 */
function InOrganisation({ id }: { id: number }) {
  const user = useUser();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const named = params.get("tenant_id")?.trim() ?? "";
  const wanted = !user.is_super_admin && /^\d{1,9}$/.test(named) && Number(named) > 0 ? Number(named) : null;
  const here = user.active?.tenant_id ?? null;
  const mine = wanted !== null && user.memberships.some((m) => m.tenant_id === wanted);
  const [settled, setSettled] = useState<number | null>(null); // the organisation whose switch has been answered
  const switching = wanted !== null && wanted !== here && mine && settled !== wanted;

  useEffect(() => {
    if (!switching || wanted === null) return;
    setActiveOrgId(wanted);
    // Forget what the last organisation loaded, and ask who the person is there.
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== ME_KEY[0] });
    void queryClient.refetchQueries({ queryKey: ME_KEY }).then(() => setSettled(wanted));
  }, [switching, wanted, queryClient]);

  if (wanted !== null && !mine) return <Gone />;
  if (wanted !== null && wanted !== here) {
    if (settled === wanted) return <Gone />; // asked, and the server put them elsewhere
    return <Skeleton aria-hidden="true" className="h-9 w-72 max-w-full" />;
  }
  return <Template id={id} />;
}

/** The dates a link names, as an unsaved view of the template; nothing when it names none, or none that make sense. */
function viewFromLink(params: URLSearchParams): Pick<ReportFilters, "range" | "date_from" | "date_to"> | null {
  const asked = params.get("range")?.trim();
  if (!asked) return null;
  const parsed = parseReportFilters(params, { canFilterTenant: false, departments: null });
  if (parsed.range !== asked) return null; // an unknown range, or custom dates that aren't a real range
  return { range: parsed.range, date_from: parsed.date_from, date_to: parsed.date_to };
}

function Template({ id }: { id: number }) {
  const user = useUser();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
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
  const [dialog, setDialog] = useState<"share" | "clone" | "schedule" | null>(null);

  const problem = template?.problem ?? null;
  const runnable = template !== undefined && problem === null && template.filters !== null;
  // The dates in a link are an unsaved view. Whoever may change the template sees them as an edit, saved only by Save
  // changes; anyone else runs the same dates as a date-only override (the server takes nothing else from them).
  const saved = template?.filters ?? null;
  const linked = viewFromLink(params);
  const differs = saved !== null && linked !== null &&
    (linked.range !== saved.range || linked.date_from !== saved.date_from || linked.date_to !== saved.date_to);
  const fromLink = differs && template?.can_manage === true ? { ...saved, ...linked } : null;
  const dateOnly = differs && template?.can_manage !== true ? linked : null;
  const unsaved = edited ?? fromLink; // what differs from the saved template, if anything
  const current = unsaved ?? saved;
  const req: TemplateRunRequest = {
    ...(unsaved ? { filters: unsaved } : {}),
    ...(dateOnly ? { dates: dateOnly } : {}),
    page: view.page,
    page_size: REPORT_PAGE_SIZE,
    sort: view.sort,
    desc: view.desc,
  };
  const run = useQuery({ ...templateRunQuery(id, req, tenantId), enabled: runnable });
  const result = run.data;

  const canManage = template?.can_manage === true;
  // Nothing to download while the server is still preparing caller numbers (it would refuse with 409).
  const canDownload = can(user, "reports.export") && options?.can_export === true && result?.preparing !== true;
  const canClone = can(user, "reports.build"); // a clone is a new saved template
  // F36: a Share holder may manage a template without Build, and the builder needs Build. A stale definition keeps
  // Edit, since the builder is where its owner chooses another column.
  const canEdit = template?.report_key === "custom" && canManage && canClone;
  // Not across all organisations (an operator must name one). The list stays for a template that can't be scheduled
  // any more (fixed dates, unreadable): those are the states that pause a schedule, and it must stay visible.
  const seesSchedules = can(user, "reports.schedule") && !(user.is_super_admin && tenantId === null);
  const canSchedule = seesSchedules && saved !== null && saved.range !== "custom";
  // The sharing choices come with the list; none (an operator across all organisations, or no Share) means no Share.
  const sharing = useQuery({ ...templatesQuery(tenantId), enabled: canManage }).data?.share_options ?? null;
  useDocumentTitle(template?.name ?? "Template");
  usePrintLightTheme();

  const save = useMutation({
    mutationFn: (stored: ReportTemplate) =>
      changeTemplate(id, { version: stored.version, filters: unsaved ?? undefined, sort: view.sort, desc: view.desc }, tenantId),
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      queryClient.setQueryData(templateKeys.one(id, tenantId), next);
      void queryClient.invalidateQueries({ queryKey: templateKeys.all });
      setEdited(null);
      setNotice("Saved");
      // The link's dates are saved now: drop them from the address, so they aren't offered as unsaved again.
      setParams((now) => {
        const rest = new URLSearchParams(now);
        for (const key of ["range", "date_from", "date_to"]) rest.delete(key);
        return rest;
      }, { replace: true });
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
  const editable = canManage && template.filters !== null;
  const rows = hasRows(result);

  return (
    <div className="report-print space-y-6">
      <ReportHeader
        reportKey={template.report_key}
        result={result}
        title={template.name}
        subtitle={template.report_title}
        actions={
          (rows || canDownload || canManage || canClone || canSchedule || canEdit) && (
            <div className="flex flex-wrap items-center gap-2 print:hidden">
              {rows && (
                <Button variant="outline" onClick={() => window.print()}>
                  <PrinterIcon data-icon="inline-start" aria-hidden="true" />
                  Print
                </Button>
              )}
              {/* A download is the saved template, so it waits while there are unsaved changes. */}
              {canDownload && runnable && unsaved === null && dateOnly === null && (
                <DownloadMenu templateId={id} tenantId={tenantId} sort={view.sort} desc={view.desc} />
              )}
              {canEdit && (
                <Button asChild variant="outline">
                  <Link to={templateEditHref(id, tenantId)}>
                    <PencilIcon data-icon="inline-start" aria-hidden="true" />
                    Edit
                  </Link>
                </Button>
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
              {canSchedule && (
                <Button variant="outline" onClick={() => setDialog("schedule")}>
                  <MailIcon data-icon="inline-start" aria-hidden="true" />
                  Schedule an email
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
      {dialog === "schedule" && canSchedule && (
        <ScheduleDialog template={template} tenantId={tenantId} open onOpenChange={(next) => setDialog(next ? "schedule" : null)} />
      )}
      {problem !== null && (
        <Alert variant="destructive">
          <InfoIcon aria-hidden="true" />
          <AlertDescription>
            {problem}
            {editable && problem !== STALE_DEFINITION && <span className="mt-1 block">Change its departments and save it.</span>}
          </AlertDescription>
        </Alert>
      )}
      {template.filters !== null &&
        (editable ? (
          <div className="space-y-2">
            <FilterChips
              reportKey={template.report_key}
              filters={current ?? template.filters}
              catalog={options}
              onChange={(partial) => change({ ...(current ?? template.filters ?? DEFAULT_FILTERS), ...partial })}
            />
            {catalog.isError && <p role="alert" className="text-sm text-destructive print:hidden">Couldn't load the filter options.</p>}
            <div className="flex flex-wrap items-center gap-3 print:hidden">
              {unsaved !== null && (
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
      {runnable && (
        <ReportBody
          reportKey={template.report_key}
          query={run}
          view={view}
          onSort={(key) => setChosen({ page: 1, sort: key, desc: key === view.sort ? !view.desc : true })}
          onPageChange={(page) => setChosen({ ...view, page: Math.max(1, Math.floor(page)) })}
          onClear={editable ? () => change({ ...DEFAULT_FILTERS }) : undefined}
          canDownload={canDownload && unsaved === null && dateOnly === null}
        />
      )}
      {seesSchedules && <SchedulesSection template={template} tenantId={tenantId} />}
      {canManage && <DeleteTemplate template={template} tenantId={tenantId} />}
    </div>
  );
}
