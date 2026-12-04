// Test helpers: what each built-in role may do, from the same table as the backend.
import type { Capability } from "@/lib/capabilities";
import roleCaps from "@/lib/role-caps.json";
import type { Me, MemberRole } from "@/types/api";

/** What each built-in role may do, as backend/permissions.py ROLE_CAPS (tests/test_frontend_role_caps.py checks). */
export const ROLE_CAPS = roleCaps as Record<MemberRole, Capability[]>;

const NEW_CAPS: Capability[] = ["contacts.view", "contacts.edit", "contacts.delete", "appointments.view"];

/** A role's capabilities with the default switches: Staff and Receptionists don't export (Receptionists can't anyway). */
export function capsFor(role: MemberRole): Capability[] {
  // Owners and Admins hold every capability, the contacts and appointments ones included.
  const caps = role === "owner" || role === "admin" ? [...new Set([...ROLE_CAPS[role], ...NEW_CAPS])] : ROLE_CAPS[role];
  return role === "staff" ? caps.filter((c) => c !== "calls.export") : [...caps];
}

/** makeMe for a member with one capability more or fewer than their role gives. */
export function withCaps(me: Me, { add = [], remove = [] }: { add?: Capability[]; remove?: Capability[] }): Me {
  if (!me.active) return me;
  const caps = [...new Set([...me.active.capabilities.filter((c) => !remove.includes(c)), ...add])].sort();
  return { ...me, active: { ...me.active, capabilities: caps } };
}
