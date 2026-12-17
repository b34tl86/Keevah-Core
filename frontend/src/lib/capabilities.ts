// What the signed-in person may do in the organisation they're using (backend/permissions.py Cap). The API
// enforces every one; the dashboard only hides what they can't use. Decide from capabilities, never from role
// names: roles are a label, and what each one can do may change.
import { useAuth } from "@/auth/auth";
import type { Me } from "@/types/api";

export type Capability =
  | "dashboard.view"
  | "calls.view"
  | "calls.transcripts"
  | "calls.export"
  | "calls.mark_returned"
  | "calls.resend_email"
  | "calls.take_over"
  | "calls.take"
  | "calls.meetings"
  | "calls.meetings_outside"
  | "settings.view"
  | "settings.reception"
  | "settings.departments"
  | "settings.staff"
  | "settings.sharing"
  | "settings.hours"
  | "settings.ai_notice"
  | "knowledge.view"
  | "knowledge.edit"
  | "members.view"
  | "members.invite"
  | "members.change_role"
  | "roles.manage"
  | "usage.view"
  | "reports.view"
  | "reports.export"
  | "reports.build"
  | "reports.schedule"
  | "reports.share"
  | "setup.run"
  | "audit.view"
  | "dial_out.manage"
  | "appointments.manage"
  | "calls.block"
  | "integrations.manage"
  | "callers.data_requests"
  | "contacts.view"
  | "contacts.edit"
  | "contacts.delete"
  | "appointments.view"
  | "branding.manage"
  | "guide.view"
  | "guide.ask"
  | "recordings.listen"
  | "recordings.download"
  | "recordings.delete"
  | "recordings.manage";

/** Appointments is one switch per organisation: off, nobody uses it there, operators included (the API refuses too). */
export const APPOINTMENT_CAPS: readonly Capability[] = ["appointments.view", "appointments.manage"];

/** Operators may do everything; a member, what the active organisation's membership gives them. */
export function can(me: Me | null | undefined, cap: Capability): boolean {
  if (!me) return false;
  if (APPOINTMENT_CAPS.includes(cap) && me.active?.appointments_enabled === false) return false;
  if (me.is_super_admin) return true;
  return me.active?.capabilities.includes(cap) ?? false;
}

export function canAny(me: Me | null | undefined, caps: readonly Capability[]): boolean {
  return caps.some((cap) => can(me, cap));
}

/** A check bound to the signed-in person. A list passes on any one of its capabilities. */
export function useCan(): (cap: Capability | readonly Capability[]) => boolean {
  const { user } = useAuth();
  return (cap) => (typeof cap === "string" ? can(user, cap) : canAny(user, cap));
}

/** The person's departments in the active organisation; null when they see every department (or are an operator). */
export function departmentsOf(me: Me | null | undefined): string[] | null {
  if (!me || me.is_super_admin) return null;
  return me.active?.departments ?? null;
}
