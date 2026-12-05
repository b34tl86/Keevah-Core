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

/** A polite message for screen readers: changes at most once every 10 s, and always ends on the latest count. */
export function useAnnounce(count: number): string {
  const [message, setMessage] = useState(() => say(count));
  const last = useRef<number | null>(null);
  useEffect(() => {
    last.current ??= Date.now();
    const since = last.current;
    const timer = setTimeout(() => {
      setMessage(say(count));
      last.current = Date.now();
    }, Math.max(0, since + THROTTLE_MS - Date.now()));
    return () => clearTimeout(timer);
  }, [count]);
  return message;
}

function Line({ call }: { call: NonNullable<ReturnType<typeof pickCall>> }) {
  const now = useNow();
  const parts = [callerOf(call), call.intent ? callReasonLabel(call.intent) : null, formatClock(elapsedSince(call.started_at, now))];
  return <span className="block truncate text-xs text-board-head-foreground">{parts.filter(Boolean).join(" · ")}</span>;
}

export function LiveStrip() {
  const { enabled, calls } = useLiveCallsContext();
  const [open, setOpen] = useState(false);
  const [seenCalls, setSeenCalls] = useState(false);
  const announcement = useAnnounce(calls.length);
  if (calls.length > 0 && !seenCalls) setSeenCalls(true);
  if (!enabled) return null;
  const picked = pickCall(calls);
  const count = calls.length;
  return (
    <>
      {/* Politely announced, but not on a page load with nobody on the line. */}
      <p role="status" aria-live="polite" className="sr-only">
        {seenCalls ? announcement : ""}
      </p>
      {picked && (
        <div className="relative flex h-[60px] items-center gap-2 bg-board-head pe-3 ps-4 animate-in slide-in-from-bottom-full duration-150 motion-reduce:animate-none">
          <span aria-hidden="true" className="absolute inset-y-0 start-0 w-1 bg-wayfinding" />
          <button
            type="button"
            className="min-h-11 min-w-0 flex-1 text-start"
            aria-label={`${count} on the line now. Open live calls`}
            onClick={() => setOpen(true)}
          >
            <span className="block text-sm font-semibold text-white">{say(count)}</span>
            <Line call={picked} />
          </button>
          <TakeCall call={picked} compact />
        </div>
      )}
      <LiveCallsSheet open={open} onOpenChange={setOpen} />
    </>
  );
}
