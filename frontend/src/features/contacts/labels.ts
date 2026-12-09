import { formatDateTime } from "@/lib/format";
import type { Contact, ContactSource } from "@/types/api";

export const SOURCE_LABELS: Record<ContactSource, string> = {
  call: "From a call",
  dial_out: "Dial-out",
  admin: "Added by an admin",
};

export const times = (n: number) => (n === 1 ? "once" : `${n} times`);

/** The history in a line: when they last called, or for a dial-out contact when it was last dialled. */
export function historyLine(contact: Contact): string | null {
  if (contact.last_called_at) return `Called ${times(contact.times_called)}, last on ${formatDateTime(contact.last_called_at)}`;
  if (contact.source === "call") return null;
  return contact.last_dialled_at
    ? `Dialled ${times(contact.times_dialled)}, last on ${formatDateTime(contact.last_dialled_at)}`
    : "Not dialled yet";
}
