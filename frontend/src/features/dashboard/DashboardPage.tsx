import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRightIcon, PhoneIncomingIcon, PhoneOffIcon, SlidersHorizontalIcon } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { DispositionBadge, ToneBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useNow } from "@/hooks/use-now";
import { callLogKeys, callLogsQuery } from "@/features/call-logs/api";
import { useTenantNames } from "@/features/tenants/api";
import {
  elapsedSince,
  formatClock,
  formatDuration,
  formatLocalTime,
  formatPercent,
  formatTime,
  getLocalTimeZone,
  humanize,
  pluralize,
} from "@/lib/format";
import { liveStatus } from "@/lib/status";
import type { LiveCall, Metrics } from "@/types/api";
import { metricsKey, metricsQuery } from "./api";
import { LiveCallDialog } from "./LiveCallDialog";
import { useLiveCalls, type LiveState } from "./use-live-calls";

const RECENT_LIMIT = 20;

export function DashboardPage() {
  const queryClient = useQueryClient();
  const [summarizingCalls, setSummarizingCalls] = useState<Map<string, LiveCall>>(new Map());
  const knownCallsRef = useRef<Map<string, LiveCall>>(new Map());

  const onCallEnded = useCallback(
    (uuid: string) => {
      void queryClient.invalidateQueries({ queryKey: metricsKey });
      void queryClient.invalidateQueries({ queryKey: callLogKeys.all });

      // Put the call into summarizingCalls so it doesn't vanish while backend summarization completes
      const lastKnown = knownCallsRef.current.get(uuid);
      if (lastKnown) {
        setSummarizingCalls((prev) => {
          const next = new Map(prev);
          next.set(uuid, { ...lastKnown, status: "ending" });
          return next;
        });
      }

      // The call record is posted after the summary is generated, a few seconds after hang-up.
      setTimeout(() => void queryClient.invalidateQueries({ queryKey: callLogKeys.all }), 5_000);
    },
    [queryClient],
  );

  const live = useLiveCalls({ onCallEnded });

  // Update known calls cache whenever live calls update
  useEffect(() => {
    for (const call of live.calls) {
      knownCallsRef.current.set(call.call_uuid, call);
    }
  }, [live.calls]);

  const metrics = useQuery(metricsQuery());
  const recent = useQuery(callLogsQuery({}, 1, RECENT_LIMIT));

  // Automatically retire summarizing calls once their completed record appears in recent logs
  useEffect(() => {
    if (!recent.data?.items.length || !summarizingCalls.size) return;
    const recentUuids = new Set(recent.data.items.map((i) => i.call_uuid).filter(Boolean));
    const toRemove: string[] = [];
    for (const [uuid] of summarizingCalls) {
      if (recentUuids.has(uuid)) {
        toRemove.push(uuid);
      }
    }
    if (toRemove.length) {
      const timer = setTimeout(() => {
        setSummarizingCalls((prev) => {
          const next = new Map(prev);
          for (const id of toRemove) next.delete(id);
          return next;
        });
      }, 4_000);
      return () => clearTimeout(timer);
    }
  }, [recent.data?.items, summarizingCalls]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Overview"
        description="What your AI receptionist is handling right now."
        actions={
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" asChild>
              <Link to="/settings">
                <SlidersHorizontalIcon data-icon="inline-start" aria-hidden="true" />
                Reception settings
              </Link>
            </Button>
            <LiveIndicator status={live.status} />
          </div>
        }
      />
      <KpiRow metrics={metrics.data} loading={metrics.isPending} liveCount={live.status === "live" ? live.calls.length : null} />
      {metrics.isError && !metrics.data && (
        <p className="text-sm text-destructive" role="alert">
          Couldn't load today's numbers. They'll retry automatically.
        </p>
      )}
      <div className="grid gap-6 xl:grid-cols-12">
        <LiveCallsCard
          calls={live.calls}
          summarizingCalls={summarizingCalls}
          status={live.status}
          recentLogs={recent.data?.items}
          className="xl:col-span-5"
        />
        <RecentCallsCard className="xl:col-span-7" />
      </div>
    </div>
  );
}

function LiveIndicator({ status }: { status: LiveState }) {
  const map = {
    live: { label: "Live", tone: "success" as const, pulse: true },
    connecting: { label: "Connecting…", tone: "neutral" as const, pulse: false },
    reconnecting: { label: "Reconnecting…", tone: "warning" as const, pulse: false },
  }[status];
  return (
    <span role="status" aria-label={`Live updates: ${map.label}`}>
      <ToneBadge tone={map.tone} dot pulse={map.pulse} className="h-7 px-3 text-sm">
        {map.label}
      </ToneBadge>
    </span>
  );
}

function KpiRow({ metrics, loading, liveCount }: { metrics?: Metrics; loading: boolean; liveCount: number | null }) {
  const tiles = [
    { label: "Calls today", value: metrics ? metrics.calls_today.toLocaleString() : null, hint: "Today · Since 00:00 UTC" },
    {
      label: "Active now",
      value: liveCount !== null ? String(liveCount) : metrics ? String(metrics.active_calls) : null,
      hint: "On the line with the AI",
    },
    { label: "Average duration", value: metrics ? formatDuration(metrics.avg_duration_seconds) : null, hint: "Calls today" },
    { label: "Transfer rate", value: metrics ? formatPercent(metrics.transfer_rate) : null, hint: "Warm-transferred to staff" },
  ];
  return (
    <dl className="grid grid-cols-2 gap-4 lg:grid-cols-4">
      {tiles.map((tile) => (
        <Card key={tile.label} size="sm" className="gap-1">
          <CardContent className="space-y-1">
            <dt className="text-sm font-medium text-muted-foreground">{tile.label}</dt>
            <dd className="font-heading text-3xl font-semibold tracking-tight">
              {tile.value ?? (loading ? <Skeleton className="h-9 w-16" /> : "—")}
            </dd>
            <dd className="text-xs text-muted-foreground">{tile.hint}</dd>
          </CardContent>
        </Card>
      ))}
    </dl>
  );
}

/** Announces only the active-call count, debounced, so screen readers aren't flooded. */
function useAnnouncedCount(count: number, status: LiveState) {
  const [announced, setAnnounced] = useState("");
  useEffect(() => {
    if (status !== "live") return;
    const timer = setTimeout(() => setAnnounced(count ? `${pluralize(count, "active call")}` : "No active calls"), 1500);
    return () => clearTimeout(timer);
  }, [count, status]);
  return announced;
}

function LiveCallsCard({
  calls,
  summarizingCalls,
  status,
  recentLogs,
  className,
}: {
  calls: LiveCall[];
  summarizingCalls: Map<string, LiveCall>;
  status: LiveState;
  recentLogs?: Array<{ id: number; call_uuid?: string | null }>;
  className?: string;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const activeCount = calls.length;
  const summarizingList = Array.from(summarizingCalls.values());
  const totalCount = activeCount + summarizingList.length;
  const announced = useAnnouncedCount(activeCount, status);

  // Selected call can be either currently active or transitioning in summarizing state
  const selected = calls.find((c) => c.call_uuid === open) ?? (open ? summarizingCalls.get(open) ?? null : null);
  const isSummarizing = Boolean(open && summarizingCalls.has(open) && !calls.some((c) => c.call_uuid === open));
  const matchingLog = open && recentLogs ? recentLogs.find((l) => l.call_uuid === open) : null;

  return (
    <Card className={className}>
      <CardHeader className="border-b">
        <CardTitle>
          <h2>Live calls</h2>
        </CardTitle>
        <CardDescription>Updates the moment the receptionist answers.</CardDescription>
        <CardAction>
          <ToneBadge tone={activeCount ? "indigo" : summarizingList.length ? "info" : "neutral"}>
            {activeCount}
            {summarizingList.length > 0 && !activeCount && <span className="text-[11px] font-normal"> · wrapping up</span>}
          </ToneBadge>
        </CardAction>
      </CardHeader>
      <CardContent className="px-0">
        <span className="sr-only" role="status">
          {announced}
        </span>
        {status === "connecting" && !totalCount ? (
          <ul className="space-y-3 px-(--card-spacing)" aria-hidden="true">
            {[0, 1].map((i) => (
              <li key={i} className="flex items-center justify-between gap-4">
                <div className="space-y-2">
                  <Skeleton className="h-4 w-36" />
                  <Skeleton className="h-3 w-24" />
                </div>
                <Skeleton className="h-4 w-10" />
              </li>
            ))}
          </ul>
        ) : totalCount ? (
          <ul className="divide-y">
            {calls.map((call) => (
              <li key={call.call_uuid}>
                <LiveCallRow call={call} onOpen={() => setOpen(call.call_uuid)} />
              </li>
            ))}
            {summarizingList.map((call) => (
              <li key={call.call_uuid}>
                <SummarizingCallRow call={call} onOpen={() => setOpen(call.call_uuid)} />
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState
            icon={PhoneIncomingIcon}
            title="No calls in progress"
            description="When the AI receptionist picks up, the caller appears here with what they need."
            className="py-10"
          />
        )}
      </CardContent>
      <LiveCallDialog
        call={selected}
        open={selected !== null}
        onOpenChange={(o) => !o && setOpen(null)}
        isSummarizing={isSummarizing}
        matchingLogId={matchingLog?.id ?? null}
      />
    </Card>
  );
}

function Elapsed({ startedAt }: { startedAt?: string | null }) {
  const now = useNow();
  if (!startedAt) return null;
  const elapsed = formatClock(elapsedSince(startedAt, now));
  return (
    <time
      dateTime={startedAt}
      aria-label={`Duration: ${elapsed}`}
      className="font-mono text-sm text-muted-foreground tabular-nums"
    >
      {elapsed}
    </time>
  );
}

function LiveCallRow({ call, onOpen }: { call: LiveCall; onOpen: () => void }) {
  const status = liveStatus(call.status);
  const name = call.caller_name || call.caller_id || "Unknown caller";
  const sub = [call.caller_company, call.caller_name ? call.caller_id : null].filter(Boolean).join(" · ");
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex w-full items-start justify-between gap-4 px-(--card-spacing) py-3 text-left transition-colors hover:bg-muted/60 focus-visible:bg-muted/60 focus-visible:outline-none"
    >
      <div className="min-w-0 space-y-1.5">
        <p className="truncate text-sm font-medium">{name}</p>
        {sub && <p className="truncate text-xs text-muted-foreground">{sub}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <ToneBadge tone={status.tone} dot pulse>
            {status.label}
          </ToneBadge>
          {call.intent && <span className="text-xs text-muted-foreground">{humanize(call.intent)}</span>}
          {call.department && (
            <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
              <ArrowRightIcon className="size-3" aria-hidden="true" />
              {humanize(call.department)}
            </span>
          )}
        </div>
      </div>
      <Elapsed startedAt={call.started_at} />
    </button>
  );
}

function SummarizingCallRow({ call, onOpen }: { call: LiveCall; onOpen: () => void }) {
  const name = call.caller_name || call.caller_id || "Unknown caller";
  const sub = [call.caller_company, call.caller_name ? call.caller_id : null].filter(Boolean).join(" · ");
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex w-full items-start justify-between gap-4 bg-muted/20 px-(--card-spacing) py-3 text-left transition-colors hover:bg-muted/60 focus-visible:bg-muted/60 focus-visible:outline-none"
    >
      <div className="min-w-0 space-y-1.5">
        <p className="truncate text-sm font-medium">{name}</p>
        {sub && <p className="truncate text-xs text-muted-foreground">{sub}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <ToneBadge tone="info" dot={false} className="gap-1">
            <Spinner className="size-2.5" />
            Summarizing…
          </ToneBadge>
          <span className="text-xs text-muted-foreground">Call ended · Posting to logs</span>
        </div>
      </div>
      <span className="text-xs text-muted-foreground">Just now</span>
    </button>
  );
}

function RecentCallsCard({ className }: { className?: string }) {
  const user = useUser();
  const tenantNames = useTenantNames();
  const showOrg = user.role === "super_admin";
  const tz = getLocalTimeZone();
  const recent = useQuery(callLogsQuery({}, 1, RECENT_LIMIT));

  return (
    <Card className={cn("overflow-hidden", className)}>
      <CardHeader className="border-b">
        <CardTitle>
          <h2>Recent calls</h2>
        </CardTitle>
        <CardDescription>The last {RECENT_LIMIT} completed calls.</CardDescription>
        <CardAction>
          <Button asChild variant="ghost" size="sm">
            <Link to="/call-logs">
              View all
              <ArrowRightIcon data-icon="inline-end" aria-hidden="true" />
            </Link>
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="px-0">
        {recent.isPending ? (
          <div className="space-y-3 px-(--card-spacing)" aria-hidden="true">
            {Array.from({ length: 5 }, (_, i) => (
              <Skeleton key={i} className="h-8 w-full" />
            ))}
          </div>
        ) : recent.isError ? (
          <ErrorState error={recent.error} onRetry={() => void recent.refetch()} />
        ) : recent.data.items.length === 0 ? (
          <EmptyState
            icon={PhoneOffIcon}
            title="No calls yet"
            description={
              user.role === "admin" ? (
                <>
                  Once your PBX routes calls to the AI receptionist they'll be listed here.{" "}
                  <Link to="/settings">Check the PBX connection</Link>.
                </>
              ) : (
                "Once the PBX routes calls to the AI receptionist they'll be listed here."
              )
            }
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="pl-(--card-spacing)">Time ({tz})</TableHead>
                <TableHead>Caller</TableHead>
                {showOrg && <TableHead className="hidden md:table-cell">Organisation</TableHead>}
                <TableHead>Outcome</TableHead>
                <TableHead className="pr-(--card-spacing) text-right">Duration</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {recent.data.items.map((log) => (
                <TableRow key={log.id} className="relative">
                  <TableCell
                    className="pl-(--card-spacing) font-mono text-muted-foreground tabular-nums"
                    title={`${formatTime(log.started_at)} UTC`}
                  >
                    {formatLocalTime(log.started_at)}
                  </TableCell>
                  <TableCell className="max-w-56">
                    {/* Stretched link: the whole row opens the call. */}
                    <Link
                      to={`/call-logs/${log.id}`}
                      className="block truncate font-medium after:absolute after:inset-0 focus-visible:outline-none"
                    >
                      {log.caller_name || log.caller_id}
                    </Link>
                    <span className="block truncate text-xs text-muted-foreground">
                      {log.caller_company || (log.caller_name ? log.caller_id : humanize(log.intent_detected))}
                    </span>
                  </TableCell>
                  {showOrg && (
                    <TableCell className="hidden text-muted-foreground md:table-cell">
                      {tenantNames.get(log.tenant_id) ?? "—"}
                    </TableCell>
                  )}
                  <TableCell>
                    <DispositionBadge value={log.disposition} />
                  </TableCell>
                  <TableCell className="pr-(--card-spacing) text-right font-mono text-muted-foreground tabular-nums">
                    {formatDuration(log.duration_seconds)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
