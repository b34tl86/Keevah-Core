import { cn } from "cn";
import { ToneBadge } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { AttentionLine } from "@/features/dashboard/LiveCallDialog";
import { SendToFallback } from "@/features/dashboard/SendToFallback";
import { TakeCall } from "@/features/dashboard/TakeCall";
import { useNow } from "@/hooks/use-now";
import { callReasonLabel } from "@/lib/callReasons";
import { elapsedSince, formatClock, humanize } from "@/lib/format";
import { formatPhone } from "@/lib/phone";
import { liveStatus } from "@/lib/status";
import type { LiveCall, LiveCallContext } from "@/types/api";
import { contextLine } from "./api";
import { BlockNumber } from "./BlockNumber";
import { SendOn } from "./SendOn";
import { waitLevel, waitSeconds, type WaitLevel } from "./wait";

const EDGE: Record<WaitLevel, string> = {
  none: "border-l-border",
  amber: "border-l-tone-warning-fg",
  red: "border-l-tone-danger-fg bg-tone-danger-bg/30",
};
const CLOCK: Record<WaitLevel, string> = {
  none: "text-foreground",
  amber: "text-tone-warning-fg",
  red: "text-tone-danger-fg",
};

/**
 * One call on the reception view: the clock that matters most at the left (how long the caller has waited, else how
 * long the call has run), who and what in the middle, and what to do about it at the right. Colour is never the only
 * signal: a waiting caller also says "Waiting" or "Waiting a long time".
 */
export function ReceptionCall({ call, context, onOpen }: { call: LiveCall; context?: LiveCallContext; onOpen: () => void }) {
  const now = useNow();
  const waited = waitSeconds(call, now);
  const level = waitLevel(call, waited);
  const number = formatPhone(call.caller_id);
  const name = call.caller_name || number || "Unknown caller";
  const sub = [call.caller_company, call.caller_name ? number : null].filter(Boolean).join(" · ");
  const status = liveStatus(call.status);
  const known = contextLine(context);
  const clock = formatClock(waited ?? elapsedSince(call.started_at, now));

  return (
    <div
      data-call={call.call_uuid}
      className={cn(
        "grid gap-x-5 gap-y-3 rounded-md border border-l-4 bg-card px-4 py-3.5 sm:grid-cols-[7.5rem_minmax(0,1fr)_auto] sm:items-center",
        EDGE[level],
        call.needs_attention && level === "none" && "border-l-tone-danger-fg bg-tone-danger-bg/30",
      )}
    >
      <div>
        <time
          className={cn("block text-3xl leading-none font-semibold tracking-tight tabular-nums", CLOCK[level])}
          aria-label={waited !== null ? `Waiting ${clock}` : `On the call ${clock}`}
        >
          {clock}
        </time>
        <p className="mt-1.5 text-xs text-muted-foreground">
          {level === "red" ? "Waiting a long time" : waited !== null ? "Waiting" : "On the call"}
        </p>
      </div>
      <div className="min-w-0 space-y-1.5">
        {call.needs_attention && <AttentionLine reason={call.attention_reason} />}
        <p className="truncate text-lg font-semibold">{name}</p>
        {sub && <p className="truncate text-sm text-muted-foreground">{sub}</p>}
        {known && <p className="text-sm text-foreground">{known}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <ToneBadge tone={status.tone} dot>
            {status.label}
          </ToneBadge>
          {call.intent && <span className="text-sm text-muted-foreground">{callReasonLabel(call.intent)}</span>}
          {call.department && <span className="text-sm text-muted-foreground">to {humanize(call.department)}</span>}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 sm:flex-col sm:items-stretch">
        <TakeCall call={call} />
        <SendToFallback call={call} />
        <SendOn call={call} />
        <BlockNumber call={call} />
        <Button type="button" variant="ghost" onClick={onOpen}>
          Details
        </Button>
      </div>
    </div>
  );
}
