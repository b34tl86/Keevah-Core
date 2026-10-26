// Settings → Organisation → Setup: what an organisation still has to do before its receptionist is ready for real
// calls, each step linking to where it's done, and the test call that proves the whole line. Admins see their own
// organisation; a super admin picks one with ?tenant_id=. Viewers never reach this page (router + API).
import { useQuery } from "@tanstack/react-query";
import { ChevronRightIcon } from "lucide-react";
import { Link, Navigate, useSearchParams } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { PageHeader, useDocumentTitle } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { tenantQuery, tenantsQuery } from "@/features/tenants/api";
import { useScrollToHash } from "@/hooks/use-scroll-to-hash";
import { isStatus } from "@/lib/errors";
import { parseTenantId } from "@/lib/params";
import { isSuper as isSuperRole } from "@/lib/roles";
import type { Setup, SetupItem } from "@/types/api";
import { scopedLink, setupQuery } from "./api";
import { TestCallCard } from "./TestCallCard";

const PAGE_TITLE = "Setup";

export function SetupPage() {
  const user = useUser();
  const [params] = useSearchParams();
  const isSuper = isSuperRole(user.role);
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : user.tenant_id;
  // A super admin who hasn't chosen yet starts on the first organisation, as Reception settings does.
  const choosing = isSuper && tenantId === null && !params.has("tenant_id");
  const tenants = useQuery({ ...tenantsQuery(), enabled: choosing });
  const setup = useQuery({ ...setupQuery(tenantId ?? 0), enabled: tenantId !== null });
  // The organisation's and its receptionist's names, for the page's sentences and the test call's status.
  const tenant = useQuery({ ...tenantQuery(tenantId ?? 0), enabled: tenantId !== null, staleTime: 60_000 });
  const ready = Boolean(setup.data) && !tenant.isPending;
  useDocumentTitle(PAGE_TITLE);
  // "/settings/setup#test-call" (the checklist's own link) opens at the card.
  useScrollToHash(ready);

  if (isSuper && tenantId === null) {
    if (!choosing) return <Navigate to="/settings/organisations" replace />;
    if (tenants.data) {
      const first = tenants.data[0];
      return <Navigate to={first ? `/settings/setup?tenant_id=${first.id}` : "/settings/organisations"} replace />;
    }
    if (tenants.isError) {
      return <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />;
    }
  }
  if (tenantId === null) {
    if (isSuper) return <Loading />;
    return (
      <ErrorState
        title="Organisation not found"
        error={new Error("Your account isn't linked to an organisation.")}
        className="min-h-[50vh]"
      />
    );
  }

  if (setup.isError && !setup.data) {
    const gone = isStatus(setup.error, 404) || isStatus(setup.error, 403);
    return (
      <div className="flex min-h-[50vh] flex-col items-center justify-center gap-2 pb-12">
        <ErrorState
          error={setup.error}
          title={gone ? "Organisation not found" : "Couldn't load the setup checklist"}
          onRetry={gone ? undefined : () => void setup.refetch()}
          className="flex-none pb-2"
        />
        {gone && isSuper && (
          <Button asChild variant="outline">
            <Link to="/settings/organisations">Back to organisations</Link>
          </Button>
        )}
      </div>
    );
  }
  if (!setup.data || !ready) return <Loading />;

  const organisation = tenant.data?.name ?? user.tenant_name ?? "this organisation";
  const receptionist = tenant.data?.receptionist_name?.trim() || "the receptionist";
  const linkFor = (item: SetupItem) => scopedLink(item.link, isSuper ? tenantId : null);

  return (
    <div className="max-w-3xl space-y-6">
      <PageHeader title={PAGE_TITLE} description={summary(setup.data, organisation)} />
      <Checklist
        id="required"
        title="Required"
        description="Each of these before the receptionist answers real calls."
        items={setup.data.items.filter((i) => i.required)}
        linkFor={linkFor}
        isSuper={isSuper}
      />
      <TestCallCard
        key={tenantId}
        tenantId={tenantId}
        organisation={organisation}
        receptionist={receptionist}
        isSuper={isSuper}
      />
      <Checklist
        id="optional"
        title="Optional"
        description="Worth doing; the receptionist works without them."
        items={setup.data.items.filter((i) => !i.required)}
        linkFor={linkFor}
        isSuper={isSuper}
      />
    </div>
  );
}

function summary(setup: Setup, organisation: string): string {
  const { required_done: done, required_total: total } = setup;
  return done >= total
    ? `${organisation} is ready for real calls: all ${total} required steps are done.`
    : `What ${organisation} still needs before its receptionist is ready for real calls: ${done} of ${total} required steps done.`;
}

function Checklist({
  id,
  title,
  description,
  items,
  linkFor,
  isSuper,
}: {
  id: string;
  title: string;
  description: string;
  items: SetupItem[];
  linkFor: (item: SetupItem) => string;
  isSuper: boolean;
}) {
  if (items.length === 0) return null;
  return (
    <Section id={id} title={title} description={description}>
      <ul className="-my-2 divide-y divide-board-rule">
        {items.map((item) => {
          // The phone wiring is the operator's to enter (super admin only); an admin can't do it themselves.
          const operatorOnly = item.key === "wiring" && !isSuper;
          return (
            <li key={item.key} className="flex items-start gap-3 py-3">
              <StateWord done={item.done} />
              <div className="min-w-0 grow">
                {operatorOnly ? (
                  <span className="font-medium">{item.label}</span>
                ) : (
                  <Link to={linkFor(item)} className="inline-flex items-center gap-1 font-medium">
                    {item.label}
                    <ChevronRightIcon aria-hidden="true" className="size-3.5 text-muted-foreground" />
                  </Link>
                )}
                {item.detail && <p className="text-xs text-muted-foreground">{item.detail}</p>}
                {operatorOnly && !item.done && (
                  <p className="text-xs text-muted-foreground">The operator enters this for you.</p>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </Section>
  );
}

/** Done or To do: a still dot and the word, never colour alone. */
function StateWord({ done }: { done: boolean }) {
  return (
    <span className="inline-flex w-16 shrink-0 items-center gap-2 pt-px text-sm">
      <span
        aria-hidden="true"
        className={cn("size-2 shrink-0 rounded-full", done ? "bg-tone-success-fg" : "border border-muted-foreground")}
      />
      <span className={cn(done ? "font-medium text-tone-success-fg" : "text-muted-foreground")}>{done ? "Done" : "To do"}</span>
    </span>
  );
}

function Loading() {
  return (
    <div className="max-w-3xl space-y-6" aria-busy="true">
      <span className="sr-only" role="status">
        Loading the setup checklist…
      </span>
      <div className="space-y-2" aria-hidden="true">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-4 w-[32rem] max-w-full" />
      </div>
      <Skeleton className="h-72 w-full" aria-hidden="true" />
      <Skeleton className="h-48 w-full" aria-hidden="true" />
    </div>
  );
}
