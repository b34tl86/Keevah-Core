// Test helpers: the built-in roles as GET /api/roles returns them, the permission list, and a member.
import { http, HttpResponse } from "msw";
import type { Capability } from "@/lib/capabilities";
import type { Member, MemberRole, PermissionGroup, RoleDef } from "@/types/api";
import { ROLE_CAPS } from "./caps";
import { server } from "./msw";

const BUILTIN: Array<[MemberRole, string, string]> = [
  ["owner", "Owner", "Everything, including other owners"],
  ["admin", "Admin", "Everything except managing owners"],
  ["manager", "Manager", "Calls, departments, opening hours and knowledge"],
  ["receptionist", "Receptionist", "Live calls, call logs and messages; takes calls to their own phone"],
  ["staff", "Staff", "Calls and messages, read only"],
];

export const ROLE_IDS: Record<MemberRole, number> = { owner: 1, admin: 2, manager: 3, receptionist: 4, staff: 5 };

/** The five built-ins. `assignable`: the keys the signed-in person may give (default: all but Owner, as an Admin). */
export function builtinRoles(assignable: readonly MemberRole[] = ["admin", "manager", "receptionist", "staff"]): RoleDef[] {
  return BUILTIN.map(([key, name, description]) => ({
    id: ROLE_IDS[key],
    key,
    name,
    description,
    caps: [...ROLE_CAPS[key]],
    is_builtin: true,
    full_access: key === "owner" || key === "admin",
    member_count: 0,
    defaults: { can_read_transcripts: true, can_export: key !== "staff" && key !== "receptionist" },
    can_assign: assignable.includes(key),
    can_edit: false,
  }));
}

export function customRole(overrides: Partial<RoleDef> = {}): RoleDef {
  return {
    id: 20,
    key: null,
    name: "Front desk",
    description: "Days only",
    caps: ["dashboard.view", "calls.view"],
    is_builtin: false,
    full_access: false,
    member_count: 0,
    defaults: { can_read_transcripts: true, can_export: true },
    can_assign: true,
    can_edit: true,
    ...overrides,
  };
}

const P = (key: Capability, label: string, explanation = `${label}.`) => ({ key, label, explanation });

/** GET /api/permissions, as backend/permissions.py CAP_INFO groups it. */
export const PERMISSION_GROUPS: PermissionGroup[] = [
  { label: "Dashboard", permissions: [P("dashboard.view", "View the dashboard")] },
  {
    label: "Live calls",
    permissions: [P("calls.take", "Take a call to their own phone"), P("calls.take_over", "Send a call to the fallback")],
  },
  {
    label: "Call logs",
    permissions: [
      P("calls.view", "View call logs and messages"),
      P("calls.transcripts", "Read transcripts"),
      P("calls.export", "Export call logs"),
      P("calls.resend_email", "Email and share calls"),
    ],
  },
  { label: "Messages", permissions: [P("calls.mark_returned", "Mark messages as returned")] },
  { label: "Knowledge", permissions: [P("knowledge.view", "View knowledge"), P("knowledge.edit", "Add and edit knowledge")] },
  {
    label: "Reception",
    permissions: [
      P("settings.view", "Open settings"),
      P("settings.reception", "Edit reception settings"),
      P("settings.ai_notice", "Edit the AI notice"),
      P("settings.departments", "Edit departments"),
      P("settings.staff", "Manage staff directory"),
      P("settings.hours", "Edit opening hours"),
      P("dial_out.manage", "Manage dialling out"),
      P("setup.run", "Run setup"),
    ],
  },
  {
    label: "People",
    permissions: [
      P("members.view", "View people"),
      P("members.invite", "Invite people"),
      P("members.change_role", "Change people's roles"),
      P("roles.manage", "Manage roles and permissions"),
    ],
  },
  {
    label: "Contacts",
    permissions: [
      P("contacts.view", "View contacts"),
      P("contacts.edit", "Add and edit contacts"),
      P("contacts.delete", "Merge and delete contacts"),
    ],
  },
  { label: "Appointments", permissions: [P("appointments.view", "View appointments")] },
  {
    label: "Reports",
    permissions: [
      P("reports.view", "View reports"),
      P("reports.export", "Download reports"),
      P("reports.schedule", "Schedule reports"),
      P("reports.build", "Build and save reports"),
      P("reports.share", "Share report templates"),
      P("usage.view", "View usage"),
      P("audit.view", "View the audit log"),
    ],
  },
];

/** Serves GET /api/roles and GET /api/permissions. */
export function mockRoles(roles: RoleDef[] = builtinRoles()) {
  server.use(
    http.get("/api/roles", () => HttpResponse.json(roles)),
    http.get("/api/permissions", () => HttpResponse.json(PERMISSION_GROUPS)),
  );
}

export function makeMember(overrides: Partial<Member> = {}): Member {
  const role = (overrides.role ?? "staff") as MemberRole;
  return {
    user_id: 5,
    tenant_id: 7,
    email: "ana.kaya@harbourline.test",
    full_name: "Ana Kaya",
    phone: null,
    role,
    role_id: ROLE_IDS[role] ?? 20,
    role_name: BUILTIN.find(([k]) => k === role)?.[1] ?? "Front desk",
    full_access: role === "owner" || role === "admin",
    capabilities: [...(ROLE_CAPS[role] ?? [])],
    can_read_transcripts: true,
    can_export: false,
    departments: null,
    extra_caps: [],
    extension: null,
    is_active: true,
    account_active: true,
    two_step_enabled: false,
    invite_status: null,
    shared_account: false,
    created_at: "2026-10-01T09:00:00",
    last_login_at: null,
    can_manage: true,
    can_resend: false,
    can_edit_account: true,
    ...overrides,
  };
}
