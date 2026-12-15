// Settings → Knowledge: what an organisation's receptionist knows and answers callers from. Admins feed it
// documents, URL links and notes, see what callers asked that it couldn't answer, and try questions. Super admins
// pick the organisation with ?tenant_id=, passed on every call; viewers never reach this page (router + API).
import { useQuery } from "@tanstack/react-query";
import { Tabs } from "radix-ui";
import { useMemo, useState } from "react";
import { Link, Navigate, useLocation, useSearchParams } from "react-router";
import { useUser } from "@/auth/auth";
import { PageHeader, useDocumentTitle } from "@/components/common/PageHeader";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { tenantQuery, tenantsQuery } from "@/features/tenants/api";
import { can } from "@/lib/capabilities";
import { isStatus } from "@/lib/errors";
import { parseTenantId } from "@/lib/params";
import { isSuper as isSuperRole } from "@/lib/roles";
import { knowledgeQuery, type KnowledgeScope } from "./api";
import { AskKeevah } from "./AskKeevah";
import { CouldntAnswer } from "./CouldntAnswer";
import { Documents } from "./Documents";
import { HowItAnswers } from "./HowItAnswers";
import { Notes, type NoteDraft } from "./Notes";
import { salesRoute } from "./format";
import { SummaryLine } from "./SummaryLine";
import { UrlLinks } from "./UrlLinks";

const PAGE_TITLE = "Knowledge";

type Tab = "documents" | "links" | "notes";
/** A link such as /settings/knowledge#notes opens that tab. */
const tabFor = (hash: string): Tab => (hash === "#links" ? "links" : hash === "#notes" ? "notes" : "documents");
const TAB =
  "-mb-px border-b-3 border-transparent px-3 pt-2 pb-2 text-sm font-semibold text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 data-[state=active]:border-sidebar-primary data-[state=active]:text-foreground max-sm:min-h-11";

export function KnowledgePage() {
  const user = useUser();
  const [params] = useSearchParams();
  const { hash } = useLocation();
  const isSuper = isSuperRole(user.role);
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : user.tenant_id;
  const scope = useMemo<KnowledgeScope>(() => (isSuper && tenantId !== null ? { tenant_id: tenantId } : {}), [isSuper, tenantId]);
  // A super admin who hasn't chosen yet starts on the first organisation, as Reception settings does.
  const choosing = isSuper && tenantId === null && !params.has("tenant_id");
  const tenants = useQuery({ ...tenantsQuery(), enabled: choosing });
  const knowledge = useQuery({ ...knowledgeQuery(scope), enabled: tenantId !== null });
  // The organisation's name and its receptionist's, for the page's sentences.
  const tenant = useQuery({ ...tenantQuery(tenantId ?? 0), enabled: tenantId !== null, staleTime: 60_000 });
  // The open "Add a note" form, for this organisation only: switching organisation closes it.
  const [draft, setDraft] = useState<(NoteDraft & { tenantId: number }) | null>(null);
  useDocumentTitle(PAGE_TITLE);
  const [tab, setTab] = useState<Tab>(() => tabFor(hash));
  const [seenHash, setSeenHash] = useState(hash);
  if (hash !== seenHash) {
    setSeenHash(hash);
    setTab(tabFor(hash));
  }

  if (isSuper && tenantId === null) {
    if (!choosing) return <Navigate to="/settings/organisations" replace />;
    if (tenants.data) {
      const first = tenants.data[0];
      return <Navigate to={first ? `/settings/knowledge?tenant_id=${first.id}${hash}` : "/settings/organisations"} replace />;
    }
    if (tenants.isError) {
      return <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />;
    }
  }
  if (!isSuper && tenantId === null) {
    return (
      <ErrorState
        title="Organisation not found"
        error={new Error("Your account isn't linked to an organisation.")}
        className="min-h-[50vh]"
      />
    );
  }

  if (knowledge.isError && !knowledge.data) {
    const gone = isStatus(knowledge.error, 404);
    return (
      <div className="flex min-h-[50vh] flex-col items-center justify-center gap-2 pb-12">
        <ErrorState
          error={knowledge.error}
          title={gone ? "Organisation not found" : "Couldn't load the knowledge base"}
          onRetry={gone ? undefined : () => void knowledge.refetch()}
          className="flex-none pb-2"
        />
        {gone && (
          <Button asChild variant="outline">
            <Link to="/settings/organisations">Back to organisations</Link>
          </Button>
        )}
      </div>
    );
  }

  const data = knowledge.data;
  if (!data || tenant.isPending || tenantId === null) {
    return (
      <div className="space-y-6" aria-busy="true">
        <span className="sr-only" role="status">
          Loading the knowledge base…
        </span>
        <div className="space-y-2" aria-hidden="true">
          <Skeleton className="h-8 w-48 max-w-full" />
          <Skeleton className="h-4 w-[32rem] max-w-full" />
        </div>
        {[2, 4, 3].map((rows, i) => (
          <Card key={i} className="gap-3 px-4" aria-hidden="true">
            <Skeleton className="h-5 w-40" />
            {Array.from({ length: rows }, (_, j) => (
              <Skeleton key={j} className="h-8 w-full" />
            ))}
          </Card>
        ))}
      </div>
    );
  }

  const organisation = tenant.data?.name ?? user.tenant_name ?? "this organisation";
  const name = tenant.data?.receptionist_name?.trim() || "the receptionist";
  const route = salesRoute(tenant.data ?? {});
  const openDraft = draft?.tenantId === tenantId ? draft : null;
  // Sections keyed by organisation, so a half-typed question or note never carries over to another one.
  const key = String(tenantId);
  // knowledge.view alone reads it; adding, changing and removing need knowledge.edit (the API refuses it too).
  const canEdit = can(user, "knowledge.edit");

  const documents = data.sources.filter((s) => s.kind === "document");
  const links = data.sources.filter((s) => s.kind === "link");
  const tabs: [Tab, string, number][] = [
    ["documents", "Documents", documents.length],
    ["links", "Links", links.length],
    ["notes", "Notes", data.notes.length],
  ];

  return (
    <div className="@container space-y-6">
      <PageHeader
        title={PAGE_TITLE}
        info={<HowItAnswers name={name} organisation={organisation} route={route} />}
        description={<SummaryLine summary={data.summary} name={name} organisation={organisation} ready={data.has_knowledge} />}
      />
      {/* One column on a narrow screen, in this order: what's waiting, trying a question, the material. */}
      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 @4xl:grid-cols-[minmax(0,1fr)_22rem] @4xl:grid-rows-[auto_1fr]">
        <CouldntAnswer
          key={`questions-${key}`}
          scope={scope}
          name={name}
          questions={data.questions}
          canEdit={canEdit}
          onAnswer={(question) => {
            setTab("notes"); // the form opens there
            setDraft({ tenantId, question });
          }}
        />
        <div className="@4xl:sticky @4xl:top-20 @4xl:col-start-2 @4xl:row-span-2 @4xl:row-start-1">
          <AskKeevah key={`ask-${key}`} scope={scope} organisation={organisation} route={route} />
        </div>
        <Tabs.Root value={tab} onValueChange={(value) => setTab(value as Tab)} className="min-w-0">
          <Tabs.List aria-label="What it knows" className="flex gap-1 border-b border-border">
            {tabs.map(([value, label, count]) => (
              <Tabs.Trigger key={value} value={value} className={TAB}>
                {label} <span className="font-normal tabular-nums">{count}</span>
              </Tabs.Trigger>
            ))}
          </Tabs.List>
          {/* All three stay mounted, so an upload's message or a half-typed note survives a change of tab. */}
          <Tabs.Content value="documents" forceMount hidden={tab !== "documents"} className="pt-3">
            <Documents key={`documents-${key}`} scope={scope} name={name} documents={documents} canEdit={canEdit} />
          </Tabs.Content>
          <Tabs.Content value="links" forceMount hidden={tab !== "links"} className="pt-3">
            <UrlLinks key={`links-${key}`} scope={scope} name={name} links={links} canEdit={canEdit} />
          </Tabs.Content>
          <Tabs.Content value="notes" forceMount hidden={tab !== "notes"} className="pt-3">
            <Notes
              key={`notes-${key}`}
              scope={scope}
              name={name}
              notes={data.notes}
              canEdit={canEdit}
              draft={openDraft}
              onAdd={() => setDraft({ tenantId, question: null })}
              onClose={() => setDraft(null)}
            />
          </Tabs.Content>
        </Tabs.Root>
      </div>
    </div>
  );
}
