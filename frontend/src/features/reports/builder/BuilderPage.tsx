// The custom report builder, at /reports/new and /reports/t/:id/edit: the filters as chips, the form beside a live
// preview, and Save. A new report is saved as a custom template (the Save as template dialog); an edit changes one.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileQuestionIcon, LockIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { getActiveOrgId } from "@/auth/active-org";
import { useUser } from "@/auth/auth";
import { PageHeader } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { SectionHead } from "@/features/dashboard/SectionHead";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { errorMessage, isStatus } from "@/lib/errors";
import { catalogQuery, reportQuery } from "../api";
import { FilterChips } from "../FilterChips";
import { usePrintLightTheme } from "../print";
import { ReportBody } from "../ReportBody";
import { SaveTemplateDialog } from "../SaveTemplateDialog";
import {
  changeTemplate, unsavedSearches, type TemplateChange, templateHref, templateKeys, templateQuery, templatesQuery, type ReportTemplate,
} from "../templates";
import { DEFAULT_DEFINITION, type CustomDefinition, type FieldInfo, type ReportFilters, type ReportRequest, type ReportResult } from "../types";
import { DEFAULT_FILTERS, parseReportFilters, REPORT_PAGE_SIZE, reportSearchParams, useReportFilters } from "../useReportFilters";
import { BuilderForm } from "./BuilderForm";
import { computedPart, definitionProblems, presented, setSort } from "./definition";

/** The preview asks once the person pauses, not on every keystroke. */
const PREVIEW_DEBOUNCE_MS = 400;

/** Whether the sort is newest first, or a chosen column this viewer may sort by. */
function sortFits(d: CustomDefinition, fields: FieldInfo[]): boolean {
  return d.sort === null || (d.columns.some((c) => c.field === d.sort) && fields.some((f) => f.key === d.sort && f.sortable));
}

function HeaderSkeleton() {
  return (
    <div aria-hidden="true" className="space-y-2">
      <Skeleton className="h-4 w-16" />
      <Skeleton className="h-9 w-72 max-w-full" />
    </div>
  );
}

export function BuilderPage() {
  const raw = useParams().id;
  if (raw === undefined) return <Builder />;
  if (!/^\d{1,9}$/.test(raw)) return <Gone />;
  return <EditTemplate key={raw} id={Number(raw)} />; // another template starts afresh
}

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

/** Loads the template, turns away what can't be edited here, and puts its saved filters in the address once. */
function EditTemplate({ id }: { id: number }) {
  const user = useUser();
  const [params, setParams] = useSearchParams();
  // Only an operator names the organisation; everyone else's requests go to their own.
  const tenantId = parseReportFilters(params, { canFilterTenant: user.is_super_admin, departments: null }).tenant_id;
  const found = useQuery(templateQuery(id, tenantId));
  const template = found.data;
  // An address that already names filters (a reload mid-edit) keeps them; otherwise the template's own go in, and
  // the builder waits until the address holds them, so the first preview runs on the saved filters.
  const [kept] = useState(() => [...params.keys()].some((key) => key !== "tenant_id"));
  const editable = template !== undefined && template.report_key === "custom" && template.can_manage;
  const wanted = editable && !kept ? reportSearchParams({ ...(template.filters ?? DEFAULT_FILTERS), tenant_id: tenantId }).toString() : null;
  const [arrived, setArrived] = useState(false); // once, so the person's own changes afterwards are never undone
  if (!arrived && wanted !== null && params.toString() === wanted) setArrived(true);
  const seeded = wanted === null || arrived;

  // Reload after a conflict: the template as it is now, its filters in the address, and a fresh builder from it.
  const [generation, setGeneration] = useState(0);
  const reload = () => {
    void found.refetch().then(({ data }) => {
      if (!data) return;
      setParams(reportSearchParams({ ...(data.filters ?? DEFAULT_FILTERS), tenant_id: tenantId }), { replace: true });
      setGeneration((g) => g + 1);
    });
  };

  useEffect(() => {
    if (wanted !== null && !arrived) setParams(new URLSearchParams(wanted), { replace: true });
  }, [wanted, arrived, setParams]);

  if (isStatus(found.error, 404)) return <Gone />;
  if (found.isError && !template) {
    return <ErrorState error={found.error} title="Couldn't load this template" onRetry={() => void found.refetch()} />;
  }
  if (!template) return <HeaderSkeleton />;
  const back = (
    <Button asChild variant="outline">
      <Link to={templateHref(template, user.is_super_admin)}>Back to the template</Link>
    </Button>
  );
  if (template.report_key !== "custom") {
    return (
      <EmptyState
        icon={FileQuestionIcon}
        title="Only a custom report can be edited here"
        description="Change a ready-made report's filters on the template itself."
        action={back}
      />
    );
  }
  if (!template.can_manage) {
    return (
      <EmptyState
        icon={LockIcon}
        title="You can't change this template"
        description="Only its owner can. Clone it to make your own."
        action={back}
      />
    );
  }
  if (!seeded) return <HeaderSkeleton />;
  return <Builder key={generation} template={template} tenantId={tenantId} onReload={reload} />;
}

function Builder({ template, tenantId = null, onReload }: {
  template?: ReportTemplate;
  tenantId?: number | null;
  /** After a 409: load the template as it is now and start the edit again from it. */
  onReload?: () => void;
}) {
  const user = useUser();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { filters: fromAddress, setFilters, clearAll } = useReportFilters();
  // A pasted list of caller numbers is for this page only, as on a report: never in the address, never saved.
  const [numberList, setNumberList] = useState<string[]>([]);
  const filters = useMemo<ReportFilters>(() => ({ ...fromAddress, number_list: numberList }), [fromAddress, numberList]);
  const [definition, setDefinition] = useState<CustomDefinition>(template?.definition ?? DEFAULT_DEFINITION);
  const [page, setPage] = useState(1);
  // The version this edit started from. A refetch (window focus) may bring a newer one, but the definition on screen
  // is still the one loaded, so the save must say which it changed: someone else's save in between answers 409.
  const [loadedVersion] = useState(template?.version ?? 0);

  const change = useMutation({
    mutationFn: ({ id, body }: { id: number; body: TemplateChange }) => changeTemplate(id, body, tenantId),
    meta: { handlesErrors: true },
    onSuccess: (next) => {
      // The template page's cached runs are of the old columns and layout, and their key doesn't carry the version.
      queryClient.removeQueries({ queryKey: [...templateKeys.all, "run", next.id] });
      queryClient.setQueryData(templateKeys.one(next.id, tenantId), next);
      void queryClient.invalidateQueries({ queryKey: templateKeys.all });
      void navigate(templateHref(next, user.is_super_admin));
    },
  });
  const resetSave = change.reset;

  const changeFilters = useCallback((partial: Partial<ReportFilters>) => {
    const { number_list: list, ...rest } = partial;
    if (list !== undefined) setNumberList(list);
    setFilters(rest);
    setPage(1);
    resetSave();
  }, [setFilters, resetSave]);
  const clearFilters = useCallback(() => {
    setNumberList([]);
    clearAll();
    setPage(1);
    resetSave();
  }, [clearAll, resetSave]);
  const changeDefinition = (next: CustomDefinition) => {
    setDefinition(next);
    setPage(1);
    resetSave();
  };
  // A column head in the preview sorts the definition itself: the same column again flips it, a new one starts descending.
  const sortBy = (key: string) => {
    if (!definition.columns.some((c) => c.field === key)) return;
    changeDefinition(key === definition.sort ? { ...definition, desc: !definition.desc } : { ...setSort(definition, key), desc: true });
  };

  const catalog = useQuery({ ...catalogQuery(filters.tenant_id), placeholderData: keepPreviousData });
  const options = catalog.isPlaceholderData ? undefined : catalog.data;
  const fields = catalog.data?.fields;
  // A saved sort by a column that isn't chosen, or isn't sortable for this viewer, goes back to newest first, once
  // the fields are known, so the Sort select and the definition agree.
  const [checkedSort, setCheckedSort] = useState(false);
  if (!checkedSort && fields) {
    setCheckedSort(true);
    if (!sortFits(definition, fields)) setDefinition(setSort(definition, null));
  }

  // Only what changes the figures is asked for (each preview counts against 30 runs a minute): names, the page and
  // the formats are laid over the answer on screen. Kept by its text, so editing a name leaves the request as it was.
  const computedText = JSON.stringify(computedPart(definition));
  const computed = useMemo<CustomDefinition>(() => JSON.parse(computedText) as CustomDefinition, [computedText]);
  // The definition rules the order (F15): the request's own sort stays null, its direction the definition's.
  const request = useMemo<ReportRequest>(
    () => ({ filters, definition: computed, page, page_size: REPORT_PAGE_SIZE, sort: null, desc: computed.desc }),
    [filters, computed, page],
  );
  const asked = useDebouncedValue(request, PREVIEW_DEBOUNCE_MS);
  const problems = definitionProblems(definition);
  // Not before the fields are known, nor on a definition whose saved sort is about to be put right.
  const runnable = problems.length === 0 && fields !== undefined && sortFits(asked.definition!, fields);
  const present = useCallback(
    (result: ReportResult) => (fields ? presented(result, definition, fields) : result),
    [definition, fields],
  );
  const preview = useQuery({ ...reportQuery("custom", asked), enabled: runnable, select: present });
  const waiting = request !== asked || preview.isFetching;
  usePrintLightTheme();

  // Saving a new report: the dialog, with the sharing choices from the person's template list.
  const [saving, setSaving] = useState(false);
  const templates = useQuery({ ...templatesQuery(filters.tenant_id), enabled: template === undefined });
  const acrossOrganisations = user.is_super_admin && filters.tenant_id === null && getActiveOrgId() === null;
  // What's saved: the filters without the organisation, and newest first, so the definition's sort rules (F15).
  const savedFilters: ReportFilters = { ...filters, tenant_id: null };

  const cancelTo = template ? templateHref(template, user.is_super_admin) : "/reports";
  const saveError = change.isError ? errorMessage(change.error) : null;
  const conflict = isStatus(change.error, 409);

  return (
    // .report-print: the print rules in index.css apply only inside a report; the preview prints, the form doesn't.
    <div className="report-print space-y-6">
      <PageHeader
        title={template?.name ?? "New report"}
        back={{ to: "/reports", label: "Reports", className: "print:hidden" }}
        actions={
          <div className="grid w-full justify-items-start gap-2 sm:justify-items-end print:hidden">
            {saveError && (
              <p role="alert" className="max-w-sm text-sm text-destructive sm:text-right">
                {saveError}
                {conflict && onReload && (
                  <Button type="button" variant="link" size="sm" className="ml-1 h-auto p-0" onClick={onReload}>
                    Reload
                  </Button>
                )}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <Button asChild variant="ghost">
                <Link to={cancelTo}>Cancel</Link>
              </Button>
              {template ? (
                <Button disabled={change.isPending} onClick={() => change.mutate({
                  id: template.id,
                  body: { version: loadedVersion, filters: savedFilters, sort: null, desc: true, definition },
                })}>
                  {change.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
                  {change.isPending ? "Saving…" : "Save changes"}
                </Button>
              ) : (
                <Button onClick={() => setSaving(true)}>Save report</Button>
              )}
            </div>
          </div>
        }
      />

      {catalog.isPending ? (
        <div aria-hidden="true" className="flex flex-wrap gap-2">
          {Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-7 w-32 rounded-full" />)}
        </div>
      ) : (
        <div className="space-y-2 print:hidden">
          <FilterChips reportKey="custom" filters={filters} catalog={options} onChange={changeFilters} />
          {template && unsavedSearches(savedFilters) && (
            <p className="text-sm text-muted-foreground">
              Caller number lists and caller name, company and reference searches aren't saved with a template.
            </p>
          )}
        </div>
      )}
      {preview.data && <p className="hidden text-sm text-muted-foreground print:block">{preview.data.chips.join(" · ")}</p>}

      {saving && template === undefined && (
        <SaveTemplateDialog
          mode="save"
          open
          onOpenChange={setSaving}
          tenantId={filters.tenant_id}
          draft={{ report_key: "custom", filters: savedFilters, sort: null, desc: true, definition }}
          options={templates.data?.share_options ?? null}
          acrossOrganisations={acrossOrganisations}
        />
      )}

      <div className="grid gap-8 lg:grid-cols-[minmax(0,24rem)_minmax(0,1fr)] print:block">
        <div className="min-w-0 print:hidden">
          {fields ? (
            <BuilderForm fields={fields} value={definition} onChange={changeDefinition} />
          ) : catalog.isError ? (
            <ErrorState error={catalog.error} title="Couldn't load the columns" onRetry={() => void catalog.refetch()} />
          ) : (
            <div aria-hidden="true" className="space-y-3">
              {Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-10 rounded-md" />)}
            </div>
          )}
        </div>

        <section aria-labelledby="builder-preview" aria-busy={waiting} className="min-w-0 space-y-4">
          <div className="print:hidden">
            <SectionHead id="builder-preview" title="Preview" />
          </div>
          {problems.length > 0 ? (
            <div className="rounded-md border border-dashed p-4 text-sm">
              <p className="font-medium">Fix this to see the preview:</p>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-muted-foreground">
                {problems.map((problem) => <li key={problem}>{problem}</li>)}
              </ul>
            </div>
          ) : (
            <ReportBody
              reportKey="custom"
              query={preview}
              view={{ page, sort: definition.sort, desc: definition.desc }}
              onSort={sortBy}
              onPageChange={(next) => setPage(Math.max(1, Math.floor(next)))}
              onClear={clearFilters}
              canDownload={false}
            />
          )}
        </section>
      </div>
    </div>
  );
}
