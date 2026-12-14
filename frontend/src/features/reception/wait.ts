// How long a caller has waited on a transfer, when that turns amber and red, and the order the reception view lists calls in.
import { parseUtc } from "@/lib/format";
import type { LiveCall } from "@/types/api";

/** Used until the organisation's own times arrive with the call (Settings → Call timing). */
export const DEFAULT_AMBER_SECONDS = 30;
export const DEFAULT_RED_SECONDS = 60;

export type WaitLevel = "none" | "amber" | "red";

/** Whole seconds a caller has waited on a transfer, or null when they aren't waiting. */
export function waitSeconds(call: LiveCall, now: number): number | null {
  const since = parseUtc(call.waiting_since)?.getTime();
  return since === undefined ? null : Math.max(0, Math.floor((now - since) / 1000));
}

export function waitLevel(call: LiveCall, seconds: number | null): WaitLevel {
  if (seconds === null) return "none";
  const amber = call.wait_amber_seconds ?? DEFAULT_AMBER_SECONDS;
  const red = Math.max(call.wait_red_seconds ?? DEFAULT_RED_SECONDS, amber + 1);
  return seconds >= red ? "red" : seconds >= amber ? "amber" : "none";
}

/**
 * Needs attention first, then the callers who are waiting (the longest wait first), then everyone else in the order
 * they rang. A call whose start time hasn't arrived goes last of its kind.
 */
export function receptionOrder(calls: LiveCall[], now: number): LiveCall[] {
  const started = (c: LiveCall) => parseUtc(c.started_at)?.getTime() ?? Number.POSITIVE_INFINITY;
  const rank = (c: LiveCall) => (c.needs_attention ? 0 : waitSeconds(c, now) !== null ? 1 : 2);
  return [...calls].sort(
    (a, b) =>
      rank(a) - rank(b) ||
      (waitSeconds(b, now) ?? 0) - (waitSeconds(a, now) ?? 0) ||
      started(a) - started(b),
  );
}
