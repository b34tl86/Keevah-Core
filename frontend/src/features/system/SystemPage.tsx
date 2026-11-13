// System health, in two columns from 1280px: on the left whether everything is working (the checks, then the outage
// history), on the right this server itself (what it runs, its updates, its backups). Problems come first.
import { useMutation, useQuery } from "@tanstack/react-query";
import { CircleCheckIcon, CircleDashedIcon, CircleXIcon, RefreshCwIcon, TriangleAlertIcon, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { cn } from "cn";
import { StateWord, ToneBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage } from "@/lib/errors";
import { formatTime, pluralize } from "@/lib/format";
import { TONE_CLASSES, type Tone } from "@/lib/status";
import { AlertsSection } from "./AlertsSection";
import { systemApi, systemStatusQuery, type CheckStatus, type ExternalCheck, type HealthCheck } from "./api";
import { BackupsSection } from "./BackupsSection";
import { UpdatesSection } from "./UpdatesSection";
import { InfoTip } from "@/components/common/InfoTip";

const STATUS: Record<CheckStatus, { label: string; tone: Tone; icon: LucideIcon; iconClass: string }> = {
  ok: { label: "OK", tone: "success", icon: CircleCheckIcon, iconClass: "text-tone-success-fg" },
  warning: { label: "Needs attention", tone: "warning", icon: TriangleAlertIcon, iconClass: "text-tone-warning-fg" },
  error: { label: "Problem", tone: "danger", icon: CircleXIcon, iconClass: "text-destructive" },
  not_configured: { label: "Not set up", tone: "neutral", icon: CircleDashedIcon, iconClass: "text-muted-foreground" },
};

export function SystemPage() {
  const status = useQuery(systemStatusQuery());
  return (
    <div className="space-y-6">
      <PageHeader
        title="System health"
        aside={status.isSuccess && <HealthPill checks={status.data.checks} />}
        description="Whether everything under the organisations is working: the database, the telephony service, the AI and email. Platform settings are in Settings."
      />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)] xl:items-start">
        <div className="min-w-0 space-y-6">
          <ReenterSection />
          <HealthSection />
          <AlertsSection />
        </div>
        {/* Narrow on wide screens: the sections lay out by the column's width, not the window's. */}
        <div className="@container min-w-0 space-y-6">
          <AboutSection />
          <UpdatesSection />
          <BackupsSection />
        </div>
      </div>
    </div>
  );
}

/** The checks in plain words beside the title: what's wrong, or that nothing is. Leads to the checks. */
function HealthPill({ checks }: { checks: HealthCheck[] }) {
  const problems = checks.filter((c) => c.status === "error").length;
  const warnings = checks.filter((c) => c.status === "warning").length;
  const [tone, words]: [Tone, string] = problems
    ? ["danger", pluralize(problems, "problem") + (warnings ? `, ${warnings} to look at` : "")]
    : warnings
      ? ["warning", pluralize(warnings, "thing to look at", "things to look at")]
      : ["success", "Everything is working"];
  return (
    <a
      href="#health"
      className={cn(
        "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium whitespace-nowrap hover:underline",
        "relative before:absolute before:inset-x-0 before:-inset-y-2.5",
        TONE_CLASSES[tone],
      )}
    >
      <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-current" />
      {words}
    </a>
  );
}

/** A check that needs someone: its state in words, and what's wrong. */
function CheckRow({ check }: { check: HealthCheck }) {
  const info = STATUS[check.status] ?? STATUS.not_configured;
  const Icon = info.icon;
  return (
    <li className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
      <Icon aria-hidden="true" className={cn("mt-0.5 size-5 shrink-0", info.iconClass)} />
      {/* The state sits beside the name, so the detail keeps the row's full width on a phone. */}
      <div className="min-w-0 flex-1 text-sm">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="font-medium">{check.label}</span>
          <ToneBadge tone={info.tone}>{info.label}</ToneBadge>
        </div>
        <div className="mt-0.5 break-words text-muted-foreground">{check.detail}</div>
      </div>
    </li>
  );
}

/** A check that's fine (or not set up): the group's heading says so, so it's just the icon, the name and the detail. */
function CompactCheck({ check }: { check: HealthCheck }) {
  const info = STATUS[check.status] ?? STATUS.not_configured;
  const Icon = info.icon;
  return (
    <li className="flex items-start gap-2.5 text-sm">
      <Icon aria-hidden="true" className={cn("mt-0.5 size-4 shrink-0", info.iconClass)} />
      <div className="min-w-0">
        <div className="font-medium">
          {check.label}
          <span className="sr-only">: {info.label}</span>
        </div>
        <div className="break-words text-muted-foreground">{check.detail}</div>
      </div>
    </li>
  );
}

function CheckGroup({
  id,
  title,
  count,
  info,
  children,
}: {
  id: string;
  title: string;
  count?: number;
  /** Behind a "?" beside the title. */
  info?: ReactNode;
  children: ReactNode;
}) {
  const heading = (
    <h3 id={id} className={cn("text-sm font-semibold", !info && "mb-3")}>
      {title}
      {count !== undefined && <span className="ml-1.5 font-normal text-muted-foreground tabular-nums">{count}</span>}
    </h3>
  );
  return (
    <section aria-labelledby={id} className="border-t pt-4 first:border-t-0 first:pt-0">
      {info ? (
        <div className="mb-2 flex items-center gap-1">
          {heading}
          <InfoTip label={title}>{info}</InfoTip>
        </div>
      ) : (
        heading
      )}
      {children}
    </section>
  );
}

const RANK: Record<CheckStatus, number> = { error: 0, warning: 1, ok: 2, not_configured: 3 };

function HealthSection() {
  const status = useQuery(systemStatusQuery());
  const checks = status.data?.checks ?? [];
  const trouble = checks.filter((c) => c.status === "error" || c.status === "warning");
  trouble.sort((a, b) => RANK[a.status] - RANK[b.status]);
  const working = checks.filter((c) => c.status === "ok");
  const notSetUp = checks.filter((c) => !(c.status in RANK) || c.status === "not_configured");
  // In the app's display time zone, like every other time.
  const checkedAt = status.dataUpdatedAt ? formatTime(new Date(status.dataUpdatedAt).toISOString()) : null;

  return (
    <Section
      id="health"
      title="Health checks"
      description={checkedAt ? `Checked live at ${checkedAt}, each time this page loads.` : "Checked live each time this page loads."}
      action={
        <Button variant="outline" size="sm" disabled={status.isFetching} onClick={() => void status.refetch()}>
          {status.isFetching ? (
            <Spinner data-icon="inline-start" aria-hidden="true" />
          ) : (
            <RefreshCwIcon data-icon="inline-start" aria-hidden="true" />
          )}
          Check again
        </Button>
      }
    >
      {status.isError ? (
        <ErrorState error={status.error} title="Couldn't run the health checks" onRetry={() => void status.refetch()} />
      ) : status.isPending ? (
        <div className="space-y-3" aria-hidden="true">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-10" />
          ))}
        </div>
      ) : (
        <div className="@container space-y-4">
          {trouble.length > 0 && (
            <CheckGroup id="health-trouble" title="Needs a look" count={trouble.length}>
              <ul aria-label="Checks that need a look" className="divide-y">
                {trouble.map((check) => (
                  <CheckRow key={check.name} check={check} />
                ))}
              </ul>
            </CheckGroup>
          )}
          {working.length > 0 && (
            <CheckGroup id="health-working" title="Working" count={working.length}>
              <ul aria-label="Checks that are working" className="grid gap-x-6 gap-y-3 @lg:grid-cols-2">
                {working.map((check) => (
                  <CompactCheck key={check.name} check={check} />
                ))}
              </ul>
            </CheckGroup>
          )}
          {notSetUp.length > 0 && (
            <CheckGroup id="health-not-set-up" title="Not set up" count={notSetUp.length}>
              <ul aria-label="Checks that aren't set up" className="grid gap-x-6 gap-y-3 @lg:grid-cols-2">
                {notSetUp.map((check) => (
                  <CompactCheck key={check.name} check={check} />
                ))}
              </ul>
            </CheckGroup>
          )}
          <CheckGroup
            id="health-outside"
            title="Outside services"
            info="These call Gemini or Asterisk and take a few seconds, so they only run when you ask."
          >
            <div className="grid gap-4 @lg:grid-cols-2">
              <ExternalCheckPanel target="gemini" label="Check Gemini models" />
              <ExternalCheckPanel target="asterisk" label="Check Asterisk manager" />
            </div>
          </CheckGroup>
        </div>
      )}
    </Section>
  );
}

/** Saved secrets this server's key can't open: a backup from another server was restored here. */
function ReenterSection() {
  const status = useQuery(systemStatusQuery());
  const items = status.data?.reenter ?? [];
  if (!items.length) return null;
  return (
    <Section
      id="reenter"
      title="Re-enter after moving servers"
      description="These were saved on the server this backup came from. Its keys stayed there, so enter each one again here."
    >
      <ul className="divide-y text-sm">
        {items.map((item) => (
          <li key={item.label} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2.5">
            <span>
              <StateWord tone="warning">{item.label}</StateWord>
              {item.count > 1 && <span className="ml-2 text-muted-foreground">{item.count} of them</span>}
            </span>
            <Link to={item.where} className="font-medium underline underline-offset-4">
              Enter it again
            </Link>
          </li>
        ))}
      </ul>
    </Section>
  );
}

/** What this server runs: set in its .env file. */
function AboutSection() {
  const status = useQuery(systemStatusQuery());
  return (
    <Section id="about" title="This server" info="Set in the server's .env file; changing these needs a restart.">
      {status.isSuccess ? (
        <dl className="divide-y text-sm">
          <AboutRow term="Version">
            <span className="font-medium tabular-nums">{status.data.version}</span>
          </AboutRow>
          <AboutRow term="Environment">
            <ToneBadge tone={status.data.environment === "production" ? "success" : "warning"}>
              {status.data.environment === "production" ? "Production" : "Development"}
            </ToneBadge>
          </AboutRow>
          <AboutRow term="Voice model">
            <span className="font-mono text-xs break-all">{status.data.live_model}</span>
          </AboutRow>
          <AboutRow term="Summary model">
            <span className="font-mono text-xs break-all">{status.data.summary_model}</span>
          </AboutRow>
          <AboutRow term="Edition">
            <span className="font-medium">{status.data.edition}</span>
          </AboutRow>
          <AboutRow term="Server id">
            <span className="font-mono text-xs break-all">{status.data.server_id}</span>
          </AboutRow>
        </dl>
      ) : status.isError ? (
        <p className="text-sm text-muted-foreground">Couldn't load these; see Health checks.</p>
      ) : (
        <Skeleton className="h-24" aria-hidden="true" />
      )}
    </Section>
  );
}

function AboutRow({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2.5 first:pt-0 last:pb-0">
      <dt className="text-muted-foreground">{term}</dt>
      <dd className="min-w-0 text-right">{children}</dd>
    </div>
  );
}

function ExternalCheckPanel({ target, label }: { target: ExternalCheck; label: string }) {
  const run = useMutation({ mutationFn: () => systemApi.runCheck(target), meta: { handlesErrors: true } });
  return (
    // "Not checked yet." beside the button; a result takes the full width below it.
    <div className="flex flex-wrap items-center gap-x-3 gap-y-3 rounded-md border p-3">
      <Button variant="outline" size="sm" disabled={run.isPending} onClick={() => run.mutate()}>
        {run.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
        {run.isPending ? "Checking…" : label}
      </Button>
      <div aria-live="polite" className={cn("min-w-0", (run.isError || run.isSuccess) && "basis-full")}>
        {run.isError ? (
          <p className="text-sm text-destructive">{errorMessage(run.error)}</p>
        ) : run.isSuccess ? (
          <ul aria-label={`${label} results`} className="divide-y">
            {run.data.checks.map((check) => (
              <CheckRow key={check.name} check={check} />
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">Not checked yet.</p>
        )}
      </div>
    </div>
  );
}
