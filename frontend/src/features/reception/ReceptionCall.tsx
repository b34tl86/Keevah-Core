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
  none: "",
  amber: "before:bg-tone-warning-fg",
  red: "bg-tone-danger-bg/30 before:bg-tone-danger-fg",
};
const CLOCK: Record<WaitLevel, string> = {
  none: "text-foreground",
  amber: "text-tone-warning-fg",
  red: "text-tone-danger-fg",
};
const BAR: Record<WaitLevel, string> = {
  none: "bg-quiet-ink",
  amber: "bg-tone-warning-fg",
  red: "bg-tone-danger-fg",
};
/** The bar is to scale: full at two minutes of waiting, or five minutes on the call. */
const BAR_FULL_WAITING = 120;
const BAR_FULL_ON_CALL = 300;

/**
 * One call, one row of the board: the clock that matters most at the left (how long the caller has waited, else how
 * long the call has run) with a bar to scale under it, who and what in the middle, and what to do about it at the
 * right: Take call and Send to… up front, the rarer actions small beneath. Colour is never the only signal: a waiting
 * caller also says "Waiting" or "Waiting a long time".
 */
export function ReceptionCall({ call, context, onOpen }: { call: LiveCall; context?: LiveCallContext; onOpen: () => void }) {
  const now = useNow();
  const waited = waitSeconds(call, now);
  const level = waitLevel(call, waited);
  const number = formatPhone(call.caller_id);
  const name = call.caller_name || number || "Unknown caller";
  const sub = [call.caller_company || call.contact_company, call.caller_name ? number : null].filter(Boolean).join(" · ");
  const status = liveStatus(call.status);
  const known = contextLine(context);
  const clock = formatClock(waited ?? elapsedSince(call.started_at, now));

  const full = waited !== null ? BAR_FULL_WAITING : BAR_FULL_ON_CALL;
  const seconds = waited ?? Math.max(0, elapsedSince(call.started_at, now));
  const percent = Math.min(100, Math.round((seconds / full) * 100));
  const urgentRow = call.needs_attention && level === "none";

  return (
    <div
      data-call={call.call_uuid}
      className={cn(
        "relative grid gap-x-4 gap-y-3 px-4 py-3.5 before:absolute before:inset-y-0 before:left-0 before:w-1 sm:grid-cols-[8.25rem_minmax(0,1fr)_12rem]",
        EDGE[level],
        urgentRow && "bg-tone-danger-bg/30 before:bg-tone-danger-fg",
      )}
    >
      <div>
        <div className="flex items-baseline justify-between gap-3 sm:block">
          <time
            className={cn("block text-3xl leading-none font-semibold tracking-tight tabular-nums", CLOCK[level])}
            aria-label={waited !== null ? `Waiting ${clock}` : `On the call ${clock}`}
          >
            {clock}
          </time>
          <p className="text-xs text-muted-foreground sm:mt-2">
            {level === "red" ? "Waiting a long time" : waited !== null ? "Waiting" : "On the call"}
          </p>
        </div>
        <div aria-hidden="true" className="mt-2 h-1.5 overflow-hidden rounded-[3px] bg-quiet-fill">
          <div className={cn("h-full rounded-[3px] transition-[width] duration-1000 ease-linear", BAR[level])} style={{ width: `${percent}%` }} />
        </div>
      </div>
      <div className="min-w-0 space-y-1">
        {call.needs_attention && <AttentionLine reason={call.attention_reason} />}
        <p className="truncate text-lg leading-tight font-semibold">{name}</p>
        {sub && <p className="truncate text-sm text-muted-foreground">{sub}</p>}
        {known && <p className="text-sm text-foreground">{known}</p>}
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 pt-1">
          <ToneBadge tone={status.tone} dot>
            {status.label}
          </ToneBadge>
          {call.intent && <span className="text-sm text-muted-foreground">{callReasonLabel(call.intent)}</span>}
          {call.department && <span className="text-sm text-muted-foreground">to {humanize(call.department)}</span>}
        </div>
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-1 sm:content-start">
        <div className="col-span-2 sm:col-span-1 [&_button]:min-h-10 [&_button]:w-full [&_button]:bg-primary [&_button]:text-primary-foreground [&_button]:hover:bg-primary/90">
          <TakeCall call={call} />
        </div>
        <div className="col-span-2 sm:col-span-1 [&_button]:min-h-10 [&_button]:w-full">
          <SendOn call={call} />
        </div>
        <div className="col-span-2 flex flex-wrap justify-between gap-x-1 sm:col-span-1 sm:justify-end [&_button]:h-auto [&_button]:min-h-7 [&_button]:border-transparent [&_button]:bg-transparent [&_button]:px-1.5 [&_button]:text-xs [&_button]:font-normal [&_button]:text-muted-foreground [&_button]:hover:text-foreground [&_button]:w-auto">
          <SendToFallback call={call} />
          <BlockNumber call={call} />
          <Button type="button" variant="ghost" onClick={onOpen}>
            Details
          </Button>
        </div>
      </div>
    </div>
  );
}
