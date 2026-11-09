// The people in one organisation (backend/routers/members.py) and the words the page uses about them.
import { queryOptions } from "@tanstack/react-query";
import { can } from "@/lib/capabilities";
import { humanize } from "@/lib/format";
import { api } from "@/lib/api";
import type { Me, Member, MemberAccountUpdate, MemberInvite, MemberRole, MemberUpdate } from "@/types/api";

export const memberKeys = {
  all: (tenantId: number) => ["members", tenantId] as const,
};

const base = (tenantId: number) => `/api/tenants/${tenantId}/members`;

/** Everyone in the organisation, invites and switched-off people included. */
export const membersQuery = (tenantId: number) =>
  queryOptions({
    queryKey: memberKeys.all(tenantId),
    queryFn: ({ signal }) => api.get<Member[]>(base(tenantId), undefined, signal),
  });

export const membersApi = {
  invite: (tenantId: number, body: MemberInvite) => api.post<Member>(base(tenantId), body),
  update: (tenantId: number, userId: number, body: MemberUpdate) => api.put<Member>(`${base(tenantId)}/${userId}`, body),
  remove: (tenantId: number, userId: number) => api.delete(`${base(tenantId)}/${userId}`),
  /** A new link; the earlier one stops working. */
  resend: (tenantId: number, userId: number) => api.post<Member>(`${base(tenantId)}/${userId}/invite`),
  updateAccount: (tenantId: number, userId: number, body: MemberAccountUpdate) =>
    api.put<Member>(`${base(tenantId)}/${userId}/account`, body),
  resetTwoStep: (tenantId: number, userId: number) => api.post<void>(`${base(tenantId)}/${userId}/two-step/reset`),
};

/** Highest first: the order roles are offered in. */
export const MEMBER_ROLE_ORDER: readonly MemberRole[] = ["owner", "admin", "manager", "staff"];
const RANK: Record<MemberRole, number> = { owner: 4, admin: 3, manager: 2, staff: 1 };

/** Roles whose switches (transcripts, export, departments) mean something; Owners and Admins always have them all. */
export const hasSwitches = (role: MemberRole) => role === "manager" || role === "staff";

/** What a new member of this role starts with (backend/permissions.py DEFAULT_ACCESS). */
export const DEFAULT_SWITCHES: Record<MemberRole, { can_read_transcripts: boolean; can_export: boolean }> = {
  owner: { can_read_transcripts: true, can_export: true },
  admin: { can_read_transcripts: true, can_export: true },
  manager: { can_read_transcripts: true, can_export: true },
  staff: { can_read_transcripts: true, can_export: false },
};

/**
 * The roles this person may give (backend/permissions.py can_grant): operators and Owners any, others with
 * members.manage their own role or lower. The one place the dashboard reasons about roles; the API decides.
 */
export function grantableRoles(me: Me): MemberRole[] {
  if (me.is_super_admin) return [...MEMBER_ROLE_ORDER];
  const role = me.active?.role;
  if (!role || !can(me, "members.manage") || !(role in RANK)) return [];
  return MEMBER_ROLE_ORDER.filter((r) => RANK[r] <= RANK[role]);
}

/** "Transcripts · Export · Sales, Support", "Transcripts · All departments", or "Full access" for Owners and Admins. */
export function accessSummary(m: Pick<Member, "role" | "can_read_transcripts" | "can_export" | "departments">): string {
  if (!hasSwitches(m.role)) return "Full access";
  const parts: string[] = [];
  if (m.can_read_transcripts) parts.push("Transcripts");
  if (m.can_export) parts.push("Export");
  parts.push(m.departments === null ? "All departments" : m.departments.map((d) => humanize(d)).join(", ") || "No departments");
  return parts.join(" · ");
}

export function memberStatus(m: Member): "Active" | "Invited" | "Invite failed" | "Switched off" {
  if (!m.is_active || !m.account_active) return "Switched off";
  if (m.invite_status === "failed") return "Invite failed";
  if (m.invite_status === "pending") return "Invited";
  return "Active";
}

/** The backend's words for why a shared account's sign-in details are locked (memberships.STEWARDS_ONLY). */
export const STEWARDS_ONLY = "This person also uses Keevah elsewhere, so only they can change their sign-in details.";
export const NO_DEPARTMENTS = "Choose at least one department, or All departments";
