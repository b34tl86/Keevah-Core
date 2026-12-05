// The phone's live strip: sits above the tab bar whenever anyone is on the line, and opens the sheet of live calls.
import { useEffect, useRef, useState } from "react";
import { TakeCall } from "@/features/dashboard/TakeCall";
import { useNow } from "@/hooks/use-now";
import { callReasonLabel } from "@/lib/callReasons";
import { elapsedSince, formatClock } from "@/lib/format";
import { useLiveCallsContext } from "./LiveCallsProvider";
import { LiveCallsSheet } from "./LiveCallsSheet";
import { callerOf, pickCall } from "./pick-call";

const THROTTLE_MS = 10_000;
const say = (count: number) => (count === 0 ? "Nobody on the line" : `${count} on the line now`);

/**
 * A polite message for screen readers: changes at most once every 10 s, and always ends on the latest count. Silent
 * until `ready` (someone has been on the line), so a page load with no calls, or a stream still connecting, says nothing.
 */
export function useAnnounce(count: number, ready = true): string {
  const [message, setMessage] = useState(() => (ready ? say(count) : ""));
  const startedBlank = useRef(!ready);
  const last = useRef<number | null>(null);
  useEffect(() => {
    if (!ready) return;
    last.current ??= startedBlank.current ? -Infinity : Date.now();
    const since = last.current;
    const timer = setTimeout(() => {
      setMessage(say(count));
      last.current = Date.now();
    }, Math.max(0, since + THROTTLE_MS - Date.now()));
    return () => clearTimeout(timer);
  }, [count, ready]);
  return message;
}

type Picked = NonNullable<ReturnType<typeof pickCall>>;

function Line({ call }: { call: Picked }) {
  const now = useNow();
  const parts = [callerOf(call), call.intent ? callReasonLabel(call.intent) : null, formatClock(elapsedSince(call.started_at, now))];
  return <span className="block truncate text-xs text-board-head-foreground">{parts.filter(Boolean).join(" · ")}</span>;
}

const SLIDE_MS = 150;

export function LiveStrip() {
  const { enabled, calls } = useLiveCallsContext();
  const [open, setOpen] = useState(false);
  // The sheet opens only from a tap: once nobody is on the line it forgets it was open, so the next call can't reopen it.
  if (open && calls.length === 0) setOpen(false);
  const [seenCalls, setSeenCalls] = useState(false);
  const announcement = useAnnounce(calls.length, seenCalls || calls.length > 0);
  const picked = pickCall(calls);
  // The strip stays mounted for its slide out: `shown` is the last call it named.
  const [shown, setShown] = useState<Picked | null>(picked);
  if (calls.length > 0 && !seenCalls) setSeenCalls(true);
  if (picked && shown !== picked) setShown(picked);
  const leaving = !picked && shown !== null;
  useEffect(() => {
    if (!leaving) return;
    const timer = setTimeout(() => setShown(null), SLIDE_MS);
    return () => clearTimeout(timer);
  }, [leaving]);
  if (!enabled) return null;
  const count = calls.length;
  return (
    <>
      <p role="status" aria-live="polite" className="sr-only">
        {announcement}
      </p>
      {shown && (
        <div
          aria-hidden={leaving || undefined}
          inert={leaving}
          className={`relative flex h-[60px] items-center gap-2 bg-board-head pe-3 ps-4 duration-150 motion-reduce:animate-none ${
            leaving ? "animate-out fill-mode-forwards slide-out-to-bottom-full" : "animate-in slide-in-from-bottom-full"
          }`}
        >
          <span aria-hidden="true" className="absolute inset-y-0 start-0 w-1 bg-wayfinding" />
          <button
            type="button"
            className="min-h-11 min-w-0 flex-1 text-start"
            aria-label={`${count} on the line now. Open live calls`}
            onClick={() => setOpen(true)}
          >
            <span className="block text-sm font-semibold text-white">{say(count)}</span>
            <Line call={shown} />
          </button>
          <TakeCall call={shown} compact />
        </div>
      )}
      <LiveCallsSheet open={open} onOpenChange={setOpen} />
    </>
  );
}
