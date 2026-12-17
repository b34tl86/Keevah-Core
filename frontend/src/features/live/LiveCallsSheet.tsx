import { ClockIcon } from "lucide-react";
import { lazy, Suspense } from "react";
import { ToneBadge } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { useUser } from "@/auth/auth";
import { OrganisationLine } from "@/features/dashboard/LiveCalls";
import { useTenantNames } from "@/features/tenants/api";
import { SendToFallback } from "@/features/dashboard/SendToFallback";
import { SendOn } from "@/features/reception/SendOn";
import { TakeCall } from "@/features/dashboard/TakeCall";
import { AttentionLine } from "@/features/dashboard/LiveCallDialog";
import { useNow } from "@/hooks/use-now";
import { callReasonLabel } from "@/lib/callReasons";
import { elapsedSince, formatClock, humanize } from "@/lib/format";
import { liveCallStatus } from "@/lib/status";
import type { LiveCall } from "@/types/api";
import { useLiveCallsContext } from "./LiveCallsProvider";
import { callerOf } from "./pick-call";

// Meetings add a panel and a dialog; the sheet is in the app shell, so they load when a card is shown.
const MeetingControls = lazy(() => import("@/features/dashboard/MeetingControls"));

function CallCard({ call, organisation }: { call: LiveCall; organisation?: string }) {
  const now = useNow();
  const status = liveCallStatus(call);
  const elapsed = formatClock(elapsedSince(call.started_at, now));
  return (
    <li className="grid gap-3 rounded-lg border p-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <OrganisationLine name={organisation} />
          <p className="font-medium [overflow-wrap:anywhere]">{callerOf(call)}</p>
          {call.intent && <p className="text-xs text-muted-foreground">{callReasonLabel(call.intent)}</p>}
        </div>
        <span className="inline-flex shrink-0 items-center gap-1.5 font-mono text-sm tabular-nums" aria-label={`Call duration: ${elapsed}`}>
          <ClockIcon className="size-4 text-muted-foreground" aria-hidden="true" />
          {elapsed}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <ToneBadge tone={status.tone} dot>
          {status.label}
        </ToneBadge>
        {call.department && <ToneBadge tone="neutral" dot={false}>{humanize(call.department)}</ToneBadge>}
        {call.needs_attention && <AttentionLine reason={call.attention_reason} />}
      </div>
      {call.taken_by && <p className="text-sm text-muted-foreground">Being put through by {call.taken_by}</p>}
      <div className="grid gap-3 [&_button]:min-h-12">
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
    </li>
  );
}

/** Every live call, as cards, in a sheet from the bottom. It closes itself when the last call ends. */
export function LiveCallsSheet({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { calls } = useLiveCallsContext();
  const user = useUser();
  const names = useTenantNames();
  // An operator with no active organisation sees every organisation's calls, so each names its own.
  const named = user.is_super_admin && !user.active;
  return (
    <Sheet open={open && calls.length > 0} onOpenChange={onOpenChange}>
      <SheetContent side="bottom" showCloseButton={false} className="max-h-[85dvh]">
        <SheetHeader className="flex-row items-start justify-between gap-3">
          <div>
            <SheetTitle>On the line now</SheetTitle>
            <SheetDescription>Calls Keeva is handling right now.</SheetDescription>
          </div>
          <Button type="button" variant="ghost" className="min-h-11 shrink-0" aria-label="Close live calls" onClick={() => onOpenChange(false)}>
            Close
          </Button>
        </SheetHeader>
        <ul className="grid gap-3 overflow-y-auto px-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
          {calls.map((call) => (
            <CallCard key={call.call_uuid} call={call} organisation={named ? names.get(call.tenant_id) : undefined} />
          ))}
        </ul>
      </SheetContent>
    </Sheet>
  );
}
