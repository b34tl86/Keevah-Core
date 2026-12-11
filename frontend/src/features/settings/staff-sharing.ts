// Who on the staff directory a call can be emailed to (backend tenants.staff_share_mode, routers/call_logs.py
// _StaffGate), in the words the Staff page and the audit log use.
import { humanize } from "@/lib/format";
import type { StaffShareMode } from "@/types/api";

export const STAFF_SHARE_MODES: ReadonlyArray<{ value: StaffShareMode; label: string; hint: string; warning?: string }> = [
  { value: "off", label: "Nobody on the staff directory", hint: "Calls can be emailed to members only." },
  {
    value: "domains",
    label: "Staff at your own domains",
    hint: "People whose address is at a domain an Owner or Admin signs in with, never Gmail, Outlook or another public provider.",
  },
  {
    value: "anyone",
    label: "Everyone on the staff directory",
    hint: "Anyone on it with an email address, at any domain, Gmail and Outlook included.",
    warning: "Anyone who can edit the staff directory can then choose where a call goes.",
  },
];

/** A mode by its label; one added later by its name. */
export const staffShareModeLabel = (mode: string): string =>
  STAFF_SHARE_MODES.find((m) => m.value === mode)?.label ?? humanize(mode);
