import { dialable } from "@/lib/phone";

/** The number to ring back for a call: the one they asked to be called on, else the one they rang from. */
export function callBackNumber(call: { callback_number: string | null; caller_id: string | null }): string | null {
  return (call.callback_number && dialable(call.callback_number)) || (call.caller_id && dialable(call.caller_id)) || null;
}
