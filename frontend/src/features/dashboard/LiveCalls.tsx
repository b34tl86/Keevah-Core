import { ArrowRightIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { cn } from "cn";
import { ToneBadge } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { RollingValue } from "@/features/board/RollingValue";
import { useNow } from "@/hooks/use-now";
import { callReasonLabel } from "@/lib/callReasons";
import { elapsedSince, formatClock, humanize, pluralize } from "@/lib/format";
import { formatPhone } from "@/lib/phone";
import { liveCallStatus } from "@/lib/status";
import { staffMatchLabel } from "@/features/call-logs/staff-match";
import type { LiveCall } from "@/types/api";
import { useCallsWithCompanies } from "@/features/reception/api";
import { count } from "./figures";
import { AttentionLine, LiveCallDialog } from "./LiveCallDialog";
import { SectionHead } from "./SectionHead";
import type { LiveState } from "./use-live-calls";

/**
 * Who is on the line now, plus calls that just ended while their summary is written. The card leads with how
 * many ("3 on the line now · 1 wrapping up"): `liveCount` is the stream's count while it is live, else the
 * dashboard's last figure, so the number is known before the list is. In the group view
 * (`organisationNames` given) each call also names its organisation.
 */
export function LiveCalls({
  calls: liveCalls,
  liveCount,
  summarizingCalls,
  status,
  recentLogs,
  organisationNames,
}: {
  calls: LiveCall[];
  liveCount: number;
  summarizingCalls: Map<string, LiveCall>;
  status: LiveState;
  recentLogs?: Array<{ id: number; call_uuid?: string | null }>;
  organisationNames?: Map<number, string>;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const calls = useCallsWithCompanies(liveCalls);
  const activeCount = calls.length;
  const summarizingList = Array.from(summarizingCalls.values());
  const totalCount = activeCount + summarizingList.length;
  const announced = useAnnouncedCount(activeCount, status, calls.filter((c) => c.needs_attention).length);

  // Selected call can be either currently active or transitioning in summarizing state
  const selected = calls.find((c) => c.call_uuid === open) ?? (open ? summarizingCalls.get(open) ?? null : null);
  const isSummarizing = Boolean(open && summarizingCalls.has(open) && !calls.some((c) => c.call_uuid === open));
  const matchingLog = open && recentLogs ? recentLogs.find((l) => l.call_uuid === open) : null;
  const wrapping = summarizingList.length;
  const isNew = useArrivals(calls, status === "live");

  return (
    <section aria-labelledby="live-calls-title" className="min-w-0 space-y-3">
      <SectionHead id="live-calls-title" title="Live calls">
        <LiveIndicator status={status} />
      </SectionHead>
      <span className="sr-only" role="status">
        {announced}
      </span>
      <div className="divide-y divide-board-rule overflow-hidden rounded-md border bg-card">
        {(liveCount > 0 || wrapping > 0) && (
          <p className="px-4 py-2.5 text-sm text-muted-foreground">
            <RollingValue value={count(liveCount)} className="font-semibold text-foreground tabular-nums" /> on the line
            now
            {wrapping > 0 && (
              <>
                {" · "}
                <RollingValue value={count(wrapping)} className="font-semibold text-foreground tabular-nums" /> wrapping
                up
              </>
            )}
          </p>
        )}
        {status === "connecting" && !totalCount ? (
          <div className="px-4 py-3" aria-hidden="true">
            <Skeleton className="h-4 w-48" />
          </div>
        ) : totalCount ? (
          <ul className="divide-y divide-board-rule">
            {calls.map((call) => (
              <li key={call.call_uuid} className={isNew(call.call_uuid) ? "board-arrive" : undefined}>
                <LiveCallRow
                  call={call}
                  organisation={organisationNames?.get(call.tenant_id)}
                  onOpen={() => setOpen(call.call_uuid)}
                />
              </li>
            ))}
            {summarizingList.map((call) => (
              <li key={call.call_uuid} className="board-settle">
                <SummarizingCallRow
                  call={call}
                  organisation={organisationNames?.get(call.tenant_id)}
                  onOpen={() => setOpen(call.call_uuid)}
                />
              </li>
            ))}
          </ul>
        ) : liveCount > 0 ? null : (
          // Nobody on the line: the plain words stand in for "0 on the line now". (A count from the dashboard
          // with no list yet means the stream is reconnecting; the count line says it until the list returns.)
          <p className="px-4 py-3 text-sm text-muted-foreground">
            <span className="font-medium text-foreground">No calls in progress.</span> When the receptionist answers,
            the caller appears here with what they need.
          </p>
        )}
      </div>
      <LiveCallDialog
        call={selected}
        open={selected !== null}
        onOpenChange={(o) => !o && setOpen(null)}
        isSummarizing={isSummarizing}
        matchingLogId={matchingLog?.id ?? null}
      />
    </section>
  );
}

function LiveIndicator({ status }: { status: LiveState }) {
  const map = {
    live: { label: "Live", tone: "success" as const },
    connecting: { label: "Connecting…", tone: "neutral" as const },
    reconnecting: { label: "Reconnecting…", tone: "warning" as const },
  }[status];
  return (
    <span role="status" aria-label={`Live updates: ${map.label}`}>
      <ToneBadge tone={map.tone} dot>
        {map.label}
      </ToneBadge>
    </span>
  );
}

/**
 * Calls that came in after the stream first went live. Those already on the line when the page opened stay
 * still; a new caller drops in, so the eye catches them. The first live render records who was already there.
 */
function useArrivals(calls: LiveCall[], live: boolean) {
  const [already, setAlready] = useState<Set<string> | null>(null);
  if (live && already === null) {
    // Adjusting state while rendering is React's pattern for reacting to a changed prop.
    setAlready(new Set(calls.map((c) => c.call_uuid)));
  }
  return (uuid: string) => already !== null && !already.has(uuid);
}

/** Announces only the active-call count, and how many need attention, debounced, so screen readers aren't flooded. */
function useAnnouncedCount(count: number, status: LiveState, attention = 0) {
  const [announced, setAnnounced] = useState("");
  useEffect(() => {
    if (status !== "live") return;
    const words = count ? pluralize(count, "active call") : "No active calls";
    const timer = setTimeout(() => setAnnounced(attention ? `${words}, ${attention} needing attention` : words), 1500);
    return () => clearTimeout(timer);
  }, [count, status, attention]);
  return announced;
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

/** The organisation a call came in for, above the caller (group view only). */
export function OrganisationLine({ name }: { name?: string }) {
  return name ? <p className="truncate text-xs font-medium text-muted-foreground">{name}</p> : null;
}

/** Who is calling: their name, or their number when they gave none; then their company and number. */
function caller(call: LiveCall) {
  const number = formatPhone(call.caller_id);
  return {
    name: call.caller_name || number || "Unknown caller",
    sub: [call.caller_company || call.contact_company, call.caller_name ? number : null].filter(Boolean).join(" · "),
  };
}

function LiveCallRow({ call, organisation, onOpen }: { call: LiveCall; organisation?: string; onOpen: () => void }) {
  const status = liveCallStatus(call);
  const { name, sub } = caller(call);
  // A colleague calling from their extension: who it was recognised as, so a missed greeting can be seen at once.
  const colleague =
    call.staff_match === "recognised" || call.staff_match === "ambiguous"
      ? staffMatchLabel(call.staff_match, call.staff_match_names)
      : null;
  return (
    <button
      type="button"
      onClick={onOpen}
      className={cn(
        "flex w-full items-start justify-between gap-4 px-4 py-3 text-left transition-colors hover:bg-muted/60 focus-visible:bg-muted/60 focus-visible:outline-none",
        // A frustrated or stuck caller stands out: a red edge, and the badge says it in words.
        call.needs_attention && "border-l-4 border-l-tone-danger-fg bg-tone-danger-bg/30 pl-3",
      )}
    >
      <div className="min-w-0 space-y-1.5">
        <OrganisationLine name={organisation} />
        {call.needs_attention && <AttentionLine reason={call.attention_reason} />}
        <p className="truncate text-sm font-medium">{name}</p>
        {sub && <p className="truncate text-xs text-muted-foreground">{sub}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <ToneBadge tone={status.tone} dot>
            {status.label}
          </ToneBadge>
          {call.intent && <span className="text-xs text-muted-foreground">{callReasonLabel(call.intent)}</span>}
          {colleague && <span className="text-xs text-muted-foreground">{colleague}</span>}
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

function SummarizingCallRow({ call, organisation, onOpen }: { call: LiveCall; organisation?: string; onOpen: () => void }) {
  const { name, sub } = caller(call);
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex w-full items-start justify-between gap-4 bg-muted/20 px-4 py-3 text-left transition-colors hover:bg-muted/60 focus-visible:bg-muted/60 focus-visible:outline-none"
    >
      <div className="min-w-0 space-y-1.5">
        <OrganisationLine name={organisation} />
        <p className="truncate text-sm font-medium">{name}</p>
        {sub && <p className="truncate text-xs text-muted-foreground">{sub}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <ToneBadge tone="info" dot={false} className="gap-1">
            <Spinner className="size-2.5" />
            Summarising…
          </ToneBadge>
          <span className="text-xs text-muted-foreground">Call ended · Posting to logs</span>
        </div>
      </div>
      <span className="text-xs text-muted-foreground">Just now</span>
    </button>
  );
}
