// System page → Outage alerts: whether alerts can reach anyone, what is down now, what happened in the last 30 days,
// and "Send test alert". The states read as the alert emails do: Down, Resolved, No longer watched.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Link } from "react-router";
import { cn } from "cn";
import { StateWord, type StateTone } from "@/components/common/badges";
import { Section } from "@/components/common/Section";
import { ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { errorMessage, isStatus } from "@/lib/errors";
import { formatDateTimeWithZone, formatLasted, parseUtc, pluralize } from "@/lib/format";
import type { Incident } from "@/types/api";
import { INCIDENT_DAYS, incidentsQuery, systemApi, systemStatusQuery, type HealthCheck } from "./api";
import { InfoTip } from "@/components/common/InfoTip";

/** The alert engine closes an incident it stops watching with this at the start of its detail. */
const UNWATCHED = "No longer watched: ";

export function AlertsSection() {
  const incidents = useQuery(incidentsQuery());
  return (
    <Section
      id="alerts"
      title="Outage alerts"
      info="The super admins are emailed when something breaks and again when it recovers. A problem opens after two failed checks in a row and closes after two good ones, so a brief blip sends nothing."
    >
      <div className="space-y-4">
        <TestAlert />
        {incidents.isError ? (
          <ErrorState error={incidents.error} title="Couldn't load the incidents" onRetry={() => void incidents.refetch()} />
        ) : incidents.isPending ? (
          <Skeleton className="h-24" aria-hidden="true" />
        ) : (
          <>
            <IncidentList title="Open now" items={incidents.data.open} empty="Nothing is down right now." />
            <IncidentList
              title={`Last ${INCIDENT_DAYS} days`}
              items={incidents.data.recent}
              empty={`No problems in the last ${INCIDENT_DAYS} days.`}
            />
          </>
        )}
      </div>
    </Section>
  );
}

/** Who alerts reach, from the status's "Outage alerts" check, so a test alert that can't go anywhere is no surprise. */
function Delivery() {
  const status = useQuery(systemStatusQuery());
  const check: HealthCheck | undefined = status.data?.checks.find((c) => c.name === "alerts");
  if (!check) return null;
  const ok = check.status === "ok";
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
      <StateWord tone={ok ? "success" : "warning"}>{check.detail}</StateWord>
      {!ok && /email server/i.test(check.detail) && <Link to="/settings/email">Email server settings</Link>}
    </p>
  );
}

/** Its title, then the incidents; with none, the title and "nothing here" share one line. */
function IncidentList({ title, items, empty }: { title: string; items: Incident[]; empty: string }) {
  const headingId = useId();
  const heading = (
    <h3 id={headingId} className="text-sm font-medium">
      {title}
    </h3>
  );
  if (items.length === 0) {
    return (
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        {heading}
        <p className="text-sm text-muted-foreground">{empty}</p>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      {heading}
      <ul aria-labelledby={headingId} className="divide-y rounded-md border">
        {items.map((incident) => (
          <IncidentRow key={incident.id} incident={incident} />
        ))}
      </ul>
    </div>
  );
}

function stateOf(incident: Incident): { word: string; tone: StateTone; detail: string } {
  if (incident.closed_at === null) return { word: "Down", tone: "danger", detail: incident.detail };
  if (incident.detail.startsWith(UNWATCHED)) {
    const why = incident.detail.slice(UNWATCHED.length);
    return { word: "No longer watched", tone: "neutral", detail: why.charAt(0).toUpperCase() + why.slice(1) };
  }
  return { word: "Resolved", tone: "success", detail: incident.detail };
}

function IncidentRow({ incident }: { incident: Incident }) {
  const { word, tone, detail } = stateOf(incident);
  const opened = parseUtc(incident.opened_at);
  const closed = parseUtc(incident.closed_at);
  return (
    <li className="space-y-1 px-3 py-3 text-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="min-w-0 font-medium break-words">{incident.title}</p>
        <StateWord tone={tone}>{word}</StateWord>
      </div>
      {detail && <p className="break-words text-muted-foreground">{detail}</p>}
      <p className="text-xs text-muted-foreground tabular-nums">
        {closed && opened ? (
          <>
            <time dateTime={incident.opened_at}>{formatDateTimeWithZone(incident.opened_at)}</time> · lasted{" "}
            {formatLasted((closed.getTime() - opened.getTime()) / 1000)}
          </>
        ) : (
          <>
            Since <time dateTime={incident.opened_at}>{formatDateTimeWithZone(incident.opened_at)}</time>
          </>
        )}
      </p>
    </li>
  );
}

function TestAlert() {
  const [error, setError] = useState<string | null>(null);
  const send = useMutation({
    mutationFn: () => systemApi.sendTestAlert(),
    meta: { handlesErrors: true },
    onMutate: () => setError(null),
    onError: (err) =>
      setError(isStatus(err, 429) ? "Too many test alerts. Wait a minute and try again." : errorMessage(err)),
  });
  const sent = send.isSuccess ? send.data.sent : null;
  return (
    <div>
      {/* Who alerts reach, and the button that tries it, on one line where there's room. */}
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <Delivery />
        <div className="flex items-center gap-1">
          <Button
            variant="outline"
            // aria-disabled, not disabled, so focus stays on the button while it sends
            aria-disabled={send.isPending || undefined}
            aria-describedby="test-alert-desc"
            className={cn(send.isPending && "cursor-not-allowed opacity-50 hover:bg-background dark:hover:bg-input/30")}
            onClick={() => {
              if (!send.isPending) send.mutate();
            }}
          >
            {send.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
            Send test alert
          </Button>
          <InfoTip label="Send test alert" id="test-alert-desc">
            Emails every active super admin, the way outage alerts go.
          </InfoTip>
        </div>
      </div>
      {/* Announced when it arrives: how many it reached. Takes no room while empty. */}
      <div role="status" className="text-sm">
        {sent !== null &&
          (sent > 0 ? (
            <p className="mt-2">
              <StateWord tone="success">Test alert emailed to {pluralize(sent, "super admin")}.</StateWord>
            </p>
          ) : (
            <span className="mt-2 flex flex-wrap items-center gap-x-2">
              <StateWord tone="warning">The test alert wasn't sent to anyone.</StateWord>{" "}
              <span className="text-muted-foreground">Check the email server, and that a super admin is active.</span>
            </span>
          ))}
      </div>
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
