import { ArrowRightIcon, ClockIcon } from "lucide-react";
import { lazy, Suspense } from "react";
import { Link } from "react-router";
import { NeedsAttentionBadge, ToneBadge } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Spinner } from "@/components/ui/spinner";
import { useNow } from "@/hooks/use-now";
import { callReasonLabel } from "@/lib/callReasons";
import { elapsedSince, formatClock, formatTime, humanize, zoneLabel } from "@/lib/format";
import { formatPhone } from "@/lib/phone";
import { liveCallStatus } from "@/lib/status";
import { callerIdReceived, staffMatchLabel } from "@/features/call-logs/staff-match";
import type { LiveCall } from "@/types/api";
import { SendOn } from "@/features/reception/SendOn";
import { SendToFallback } from "./SendToFallback";
import { TakeCall } from "./TakeCall";

// Meetings add a panel and a dialog; they load when a live card is opened.
const MeetingControls = lazy(() => import("./MeetingControls"));

/**
 * A call in progress has no call-log record yet (it's written after hang-up), so it can't link
 * to /call-logs/:id. This shows what the receptionist has gathered so far, and gracefully stays open
 * with a summarizing state once the call ends instead of abruptly slamming shut.
 */
export function LiveCallDialog({
  call,
  open,
  onOpenChange,
  isSummarizing,
  matchingLogId,
}: {
  call: LiveCall | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  isSummarizing?: boolean;
  matchingLogId?: number | null;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        {call && <LiveCallDetails call={call} isSummarizing={isSummarizing} matchingLogId={matchingLogId} />}
      </DialogContent>
    </Dialog>
  );
}

/** "Needs attention · Asked for a person": the caller is frustrated or stuck, so a receptionist may take the call. */
export function AttentionLine({ reason }: { reason?: string | null }) {
  return (
    <p className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
      <NeedsAttentionBadge />
      {reason && <span className="text-xs font-medium [overflow-wrap:anywhere] text-tone-danger-fg">{reason}</span>}
    </p>
  );
}

// Mounted only while the dialog is open, so its 1-second clock doesn't tick in the background.
function LiveCallDetails({
  call,
  isSummarizing,
  matchingLogId,
}: {
  call: LiveCall;
  isSummarizing?: boolean;
  matchingLogId?: number | null;
}) {
  const now = useNow();
  const status = liveCallStatus(call);
  const elapsed = formatClock(elapsedSince(call.started_at, now));
  const rows: Array<[string, string | null | undefined]> = [
    ["Caller number", formatPhone(call.caller_id)],
    // What the phone system sent and who it matched on the staff list (issue #28).
    ...(call.staff_match
      ? ([
          ["Caller ID received", callerIdReceived(call.caller_id, call.caller_id_name)],
          ["Staff", staffMatchLabel(call.staff_match, call.staff_match_names)],
        ] as Array<[string, string | null]>)
      : []),
    ["Company", call.caller_company || call.contact_company],
    ["Reason for calling", call.intent ? callReasonLabel(call.intent) : null],
    ["Transfer target", call.department ? humanize(call.department) : null],
    ...(call.taken_by ? [["Being put through by", call.taken_by] as [string, string]] : []),
    [
      "Answered at",
      call.started_at ? `${formatTime(call.started_at)} ${zoneLabel()}` : null,
    ],
  ];

  return (
    <>
      <DialogHeader>
        <DialogTitle>{call.caller_name || formatPhone(call.caller_id) || "Unknown caller"}</DialogTitle>
        <DialogDescription>
          {isSummarizing
            ? "Call ended. Details gathered by the receptionist are preserved below."
            : "Call in progress. Details fill in as the receptionist learns them."}
        </DialogDescription>
      </DialogHeader>
      <div className="flex items-center justify-between rounded-lg bg-muted px-3 py-2">
        {isSummarizing ? (
          <ToneBadge tone="neutral" dot={false}>
            Call ended
          </ToneBadge>
        ) : (
          <ToneBadge tone={status.tone} dot>
            {status.label}
          </ToneBadge>
        )}
        <span
          className="inline-flex items-center gap-1.5 font-mono text-sm tabular-nums"
          aria-label={`Call duration: ${elapsed}`}
        >
          <ClockIcon className="size-4 text-muted-foreground" aria-hidden="true" />
          {elapsed}
        </span>
      </div>
      {call.needs_attention && !isSummarizing && (
        <div className="space-y-1 rounded-lg border border-tone-danger-fg/40 bg-tone-danger-bg/40 px-3 py-2">
          <AttentionLine reason={call.attention_reason} />
          <p className="text-xs text-muted-foreground">
            The caller seems frustrated or stuck. Take the call, or send it to the fallback, if you can.
          </p>
        </div>
      )}
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="font-medium">{value || "—"}</dd>
          </div>
        ))}
      </dl>

      {isSummarizing ? (
        <div role="status" aria-live="polite" className="pt-1">
          {matchingLogId ? (
            <div className="flex items-center justify-between rounded-lg border border-tone-success-border bg-tone-success-bg/40 p-3 text-xs">
              <div>
                <p className="font-medium text-foreground">Summary & call record ready</p>
                <p className="text-muted-foreground">The full transcript has been posted.</p>
              </div>
              <Button asChild size="sm" variant="outline" className="h-8 gap-1.5 text-xs">
                <Link to={`/call-logs/${matchingLogId}`}>
                  View log
                  <ArrowRightIcon className="size-3" aria-hidden="true" />
                </Link>
              </Button>
            </div>
          ) : (
            <div className="flex items-center gap-2.5 rounded-lg border border-border/60 bg-muted/50 p-3 text-xs text-muted-foreground">
              <Spinner className="size-3.5 shrink-0" />
              <span>The AI receptionist is generating the call transcript, summary, and action items…</span>
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="grid gap-3">
            {call.status !== "meeting" && (
              <>
                <TakeCall call={call} />
                <SendOn call={call} />
                <SendToFallback call={call} />
              </>
            )}
            <Suspense fallback={null}>
              <MeetingControls call={call} />
            </Suspense>
          </div>
          <p className="text-sm text-muted-foreground">
            The transcript, AI summary and action items appear in Call logs once the call ends.
          </p>
        </>
      )}
    </>
  );
}
