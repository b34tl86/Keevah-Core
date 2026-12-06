import { formatPhone } from "@/lib/phone";
import type { LiveCall } from "@/types/api";

const startedAt = (call: LiveCall) => (call.started_at ? Date.parse(call.started_at) : Infinity);
const earliest = (calls: LiveCall[]) => calls.reduce((a, b) => (startedAt(b) < startedAt(a) ? b : a));

/** The call the phone strip names: the earliest one that needs attention, else the earliest one. */
export function pickCall(calls: LiveCall[]): LiveCall | null {
  if (!calls.length) return null;
  const waiting = calls.filter((c) => c.needs_attention === true);
  return earliest(waiting.length ? waiting : calls);
}

export const callerOf = (call: LiveCall) => call.caller_name || formatPhone(call.caller_id) || "Unknown caller";
