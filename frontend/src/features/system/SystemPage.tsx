import { useMutation, useQuery } from "@tanstack/react-query";
import { CircleCheckIcon, CircleDashedIcon, CircleXIcon, RefreshCwIcon, TriangleAlertIcon, type LucideIcon } from "lucide-react";
import { cn } from "cn";
import { ToneBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage } from "@/lib/errors";
import type { Tone } from "@/lib/status";
import { AlertsSection } from "./AlertsSection";
import { systemApi, systemStatusQuery, type CheckStatus, type ExternalCheck, type HealthCheck } from "./api";
import { BackupsSection } from "./BackupsSection";
import { UpdatesSection } from "./UpdatesSection";

const STATUS: Record<CheckStatus, { label: string; tone: Tone; icon: LucideIcon; iconClass: string }> = {
  ok: { label: "OK", tone: "success", icon: CircleCheckIcon, iconClass: "text-tone-success-fg" },
  warning: { label: "Needs attention", tone: "warning", icon: TriangleAlertIcon, iconClass: "text-tone-warning-fg" },
  error: { label: "Problem", tone: "danger", icon: CircleXIcon, iconClass: "text-destructive" },
  not_configured: { label: "Not set up", tone: "neutral", icon: CircleDashedIcon, iconClass: "text-muted-foreground" },
};

export function SystemPage() {
  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader
        title="System health"
        description="Is everything under the organisations working: the database, the telephony service, the AI, email. Platform settings are in Settings."
      />
      <HealthSection />
      <UpdatesSection />
      <AlertsSection />
      <BackupsSection />
    </div>
  );
}

function CheckRow({ check }: { check: HealthCheck }) {
  const info = STATUS[check.status] ?? STATUS.not_configured;
  const Icon = info.icon;
  return (
    <li className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
      <Icon aria-hidden="true" className={cn("mt-0.5 size-5 shrink-0", info.iconClass)} />
      <div className="min-w-0 flex-1 text-sm">
        <div className="font-medium">{check.label}</div>
        <div className="break-words text-muted-foreground">{check.detail}</div>
      </div>
      <ToneBadge tone={info.tone}>{info.label}</ToneBadge>
    </li>
  );
}

function HealthSection() {
  const status = useQuery(systemStatusQuery());
  return (
    <>
      <Section
        id="about"
        title="About"
        description="Set in the server's .env file; changing these needs a restart."
      >
        {status.isSuccess ? (
          <dl className="grid gap-x-6 gap-y-4 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-muted-foreground">Version</dt>
              <dd className="font-medium tabular-nums">{status.data.version}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Environment</dt>
              <dd className="pt-0.5">
                <ToneBadge tone={status.data.environment === "production" ? "success" : "warning"}>
                  {status.data.environment === "production" ? "Production" : "Development"}
                </ToneBadge>
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Voice model</dt>
              <dd className="font-mono text-xs break-all">{status.data.live_model}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Summary model</dt>
              <dd className="font-mono text-xs break-all">{status.data.summary_model}</dd>
            </div>
          </dl>
        ) : status.isError ? null : (
          <Skeleton className="h-16" aria-hidden="true" />
        )}
      </Section>

      <Section
        id="health"
        title="Health checks"
        description="Checked live each time this page loads."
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
          <ul aria-label="Health checks" className="divide-y">
            {status.data.checks.map((check) => (
              <CheckRow key={check.name} check={check} />
            ))}
          </ul>
        )}
        <div className="mt-6 border-t pt-4">
          <h3 className="text-sm font-medium">Outside services</h3>
          <p className="mt-1 text-sm text-muted-foreground">
            These call Gemini or Asterisk and take a few seconds, so they only run when you ask.
          </p>
          <div className="mt-3 grid gap-4 sm:grid-cols-2">
            <ExternalCheckPanel target="gemini" label="Check Gemini models" />
            <ExternalCheckPanel target="asterisk" label="Check Asterisk manager" />
          </div>
        </div>
      </Section>
    </>
  );
}

function ExternalCheckPanel({ target, label }: { target: ExternalCheck; label: string }) {
  const run = useMutation({ mutationFn: () => systemApi.runCheck(target), meta: { handlesErrors: true } });
  return (
    <div className="rounded-lg border p-3">
      <Button variant="outline" size="sm" disabled={run.isPending} onClick={() => run.mutate()}>
        {run.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
        {run.isPending ? "Checking…" : label}
      </Button>
      <div aria-live="polite" className="mt-3">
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

// Number inputs hold text; validate it as text (like the PBX port in Reception settings), then convert.
