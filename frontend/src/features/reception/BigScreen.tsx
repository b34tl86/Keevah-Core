import { cn } from "cn";
import { XIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { useNow } from "@/hooks/use-now";
import { callReasonLabel } from "@/lib/callReasons";
import { elapsedSince, formatClock, humanize } from "@/lib/format";
import { formatPhone } from "@/lib/phone";
import { liveStatus } from "@/lib/status";
import type { LiveCall } from "@/types/api";
import { receptionOrder, waitLevel, waitSeconds, type WaitLevel } from "./wait";

const NAMES_KEY = "keevah.bigScreen.names";
const readNames = () => {
  try {
    return localStorage.getItem(NAMES_KEY) === "1";
  } catch {
    return false;
  }
};

const TONE: Record<WaitLevel, string> = {
  none: "border-border",
  amber: "border-tone-warning-fg",
  red: "border-tone-danger-fg bg-tone-danger-bg/40",
};
const CLOCK: Record<WaitLevel, string> = {
  none: "text-foreground",
  amber: "text-tone-warning-fg",
  red: "text-tone-danger-fg",
};

/**
 * A page for a monitor or TV at the front desk: the live calls and how long each caller has waited, in large type.
 * No caller names or numbers unless someone switches them on here (kept in this browser), because a screen in a
 * public area is seen by everyone in the room. Close with the button or Escape.
 */
export function BigScreen({ calls, onClose }: { calls: LiveCall[]; onClose: () => void }) {
  const now = useNow();
  const [names, setNames] = useState(readNames);
  const ordered = receptionOrder(calls, now);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const toggleNames = () => {
    const next = !names;
    setNames(next);
    try {
      localStorage.setItem(NAMES_KEY, next ? "1" : "0");
    } catch {
      // storage blocked: names stay off after a reload
    }
  };

  return (
    <div role="region" aria-label="Big screen" className="fixed inset-0 z-50 overflow-auto bg-background p-8">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-3xl font-semibold">
          {ordered.length ? `${ordered.length} on the line` : "No calls on the line"}
        </h2>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={names} onChange={toggleNames} />
            Show caller names
          </label>
          <Button type="button" variant="outline" onClick={onClose}>
            <XIcon data-icon="inline-start" aria-hidden="true" />
            Close big screen
          </Button>
        </div>
      </div>
      <ul className="grid gap-4 [grid-template-columns:repeat(auto-fill,minmax(20rem,1fr))]">
        {ordered.map((call) => {
          const waited = waitSeconds(call, now);
          const level = waitLevel(call, waited);
          const status = liveStatus(call.status);
          const who = call.caller_name || formatPhone(call.caller_id) || "Caller";
          return (
            <li key={call.call_uuid} className={cn("rounded-lg border-2 bg-card p-6", TONE[level])}>
              <time
                className={cn("block text-7xl leading-none font-semibold tabular-nums", CLOCK[level])}
                aria-label={waited !== null ? `Waiting ${formatClock(waited)}` : `On the call ${formatClock(elapsedSince(call.started_at, now))}`}
              >
                {formatClock(waited ?? elapsedSince(call.started_at, now))}
              </time>
              <p className="mt-3 text-xl">
                {level === "red" ? "Waiting a long time" : waited !== null ? "Waiting" : "On the call"} · {status.label}
              </p>
              <p className="mt-1 text-lg text-muted-foreground">
                {[call.intent ? callReasonLabel(call.intent) : null, call.department ? `to ${humanize(call.department)}` : null]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
              {names && <p className="mt-3 text-2xl font-medium">{who}</p>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
