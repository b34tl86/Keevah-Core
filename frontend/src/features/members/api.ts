// The people in one organisation (backend/routers/members.py), its roles (backend/routers/roles.py), and the words
// the pages use about them. Which roles someone may give, and a role's defaults, come from the API.
import { queryOptions } from "@tanstack/react-query";
import type { StateTone } from "@/components/common/badges";
import { api } from "@/lib/api";
import type { Capability } from "@/lib/capabilities";
import { humanize } from "@/lib/format";
import type {
  Member,
  MemberAccountUpdate,
  MemberInvite,
  MemberUpdate,
  PermissionGroup,
  RoleDef,
  RoleInput,
  RoleKey,
} from "@/types/api";

export const memberKeys = {
  all: (tenantId: number) => ["members", tenantId] as const,
};

export const roleKeys = {
  all: (tenantId: number) => ["roles", tenantId] as const,
  permissions: ["permissions"] as const,
};

const base = (tenantId: number) => `/api/tenants/${tenantId}/members`;

/** Everyone in the organisation, invites and switched-off people included. */
export const membersQuery = (tenantId: number) =>
  queryOptions({
    queryKey: memberKeys.all(tenantId),
    queryFn: ({ signal }) => api.get<Member[]>(base(tenantId), undefined, signal),
  });

/** The roles the organisation can use: built-ins highest first, then its own by name. */
export const rolesQuery = (tenantId: number) =>
  queryOptions({
    queryKey: roleKeys.all(tenantId),
    queryFn: ({ signal }) => api.get<RoleDef[]>("/api/roles", { tenant_id: tenantId }, signal),
  });

/** Every capability a role can hold, grouped, each with what it allows. The same for everyone. */
export const permissionsQuery = () =>
  queryOptions({
    queryKey: roleKeys.permissions,
    queryFn: ({ signal }) => api.get<PermissionGroup[]>("/api/permissions", undefined, signal),
    staleTime: Infinity,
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

const scoped = (tenantId: number) => ({ tenant_id: tenantId });

export const rolesApi = {
  create: (tenantId: number, body: RoleInput) => api.post<RoleDef>(`/api/roles`, body, scoped(tenantId)),
  update: (tenantId: number, roleId: number, body: Partial<RoleInput>) =>
    api.patch<RoleDef>(`/api/roles/${roleId}`, body, scoped(tenantId)),
  remove: (tenantId: number, roleId: number) => api.delete(`/api/roles/${roleId}`, scoped(tenantId)),
  duplicate: (tenantId: number, roleId: number) => api.post<RoleDef>(`/api/roles/${roleId}/duplicate`, undefined, scoped(tenantId)),
};

/** Highest first: the order people are listed in. Custom roles come last. */
export const ROLE_ORDER: readonly RoleKey[] = ["owner", "admin", "manager", "receptionist", "staff", "custom"];

/** Roles whose switches (transcripts, export, departments) mean something; Owners and Admins always have them all. */
export const hasSwitches = (role: Pick<RoleDef, "full_access"> | undefined) => role !== undefined && !role.full_access;

/** What can be given to one person on top of their role, in the order the dialog lists it. */
export const EXTRA_ACCESS: ReadonlyArray<{ cap: Capability; label: string; hint: string }> = [
  { cap: "contacts.view", label: "View contacts", hint: "See the contacts list." },
  { cap: "contacts.edit", label: "Add and edit contacts", hint: "Add, change and answer name suggestions. Includes viewing." },
  { cap: "contacts.delete", label: "Merge and delete contacts", hint: "Merge duplicates and delete contacts. Includes viewing." },
  { cap: "appointments.view", label: "View appointments", hint: "See the Appointments list and the ones on each call." },
  { cap: "appointments.manage", label: "Manage appointments", hint: "Connect calendars and set the bookable hours and booking rules under Settings → Appointments. Includes viewing." },
  { cap: "branding.manage", label: "Manage branding", hint: "Change the theme, colours, typeface and font files, logo and email footer under Settings → Branding." },
  { cap: "settings.staff", label: "Manage staff directory", hint: "See and edit the staff list (names, extensions, departments and email addresses). Not dial-out PINs." },
  { cap: "settings.sharing", label: "Manage who calls can be emailed to", hint: "Choose whether calls can be emailed to people on the staff directory, and to which of them, under Settings → Staff directory." },
  { cap: "guide.view", label: "About Keevah", hint: "Open the About Keevah page: how to get started, what Keevah can do and what's new." },
  { cap: "guide.ask", label: "Ask for help", hint: "Ask questions about using Keevah and get answers from its manuals. Questions are sent to Google's Gemini. Includes About Keevah." },
  { cap: "calls.meetings", label: "Start meetings", hint: "Bring colleagues into a call in progress and talk it over together." },
  { cap: "calls.meetings_outside", label: "Add outside numbers to meetings", hint: "Dial an outside number into a meeting. Includes starting meetings." },
  { cap: "calls.resend_email", label: "Email and share calls", hint: "Email a call's details, summary and, when they can read transcripts, the transcript, to members and staff-directory people." },
];
const EXTRA_CAPS = new Set<Capability>(EXTRA_ACCESS.map((e) => e.cap));

/** Contacts edit and delete include view, Manage appointments includes View appointments, and Ask for help includes About Keevah, as the API stores them. */
export function withImpliedView(extras: readonly Capability[]): Capability[] {
  const out = new Set(extras);
  if (out.has("contacts.edit") || out.has("contacts.delete")) out.add("contacts.view");
  if (out.has("appointments.manage")) out.add("appointments.view");
  if (out.has("guide.ask")) out.add("guide.view");
  if (out.has("calls.meetings_outside")) out.add("calls.meetings");
  return [...out].sort();
}

/** "Transcripts · Export · Sales, Support", "Transcripts · All departments", or "Full access" for Owners and Admins; extra access follows ("Contacts: edit · Appointments"). */
export function accessSummary(
  m: Pick<Member, "full_access" | "can_read_transcripts" | "can_export" | "departments"> & { extra_caps?: readonly Capability[] },
): string {
  if (m.full_access) return "Full access";
  const parts: string[] = [];
  if (m.can_read_transcripts) parts.push("Transcripts");
  if (m.can_export) parts.push("Export");
  parts.push(m.departments === null ? "All departments" : m.departments.map((d) => humanize(d)).join(", ") || "No departments");
  const extras = m.extra_caps ?? [];
  const contacts = extras.includes("contacts.delete") ? "delete" : extras.includes("contacts.edit") ? "edit" : extras.includes("contacts.view") ? "view" : null;
  if (contacts) parts.push(`Contacts: ${contacts}`);
  if (extras.includes("appointments.manage")) parts.push("Appointments: manage");
  else if (extras.includes("appointments.view")) parts.push("Appointments");
  if (extras.includes("branding.manage")) parts.push("Branding");
  if (extras.includes("settings.staff")) parts.push("Staff directory");
  if (extras.includes("settings.sharing")) parts.push("Emailing calls");
  if (extras.includes("calls.resend_email")) parts.push("Sharing calls");
  if (extras.includes("calls.meetings_outside")) parts.push("Meetings: outside numbers");
  else if (extras.includes("calls.meetings")) parts.push("Meetings");
  if (extras.includes("guide.ask")) parts.push("Ask for help");
  else if (extras.includes("guide.view")) parts.push("About Keevah");
  return parts.join(" · ");
}

export function memberStatus(m: Member): "Active" | "Invited" | "Invite failed" | "Switched off" {
  if (!m.is_active || !m.account_active) return "Switched off";
  if (m.invite_status === "failed") return "Invite failed";
  if (m.invite_status === "pending") return "Invited";
  return "Active";
}

export const STATUS_TONE: Record<ReturnType<typeof memberStatus>, StateTone> = {
  Active: "success",
  Invited: "progress",
  "Invite failed": "danger",
  "Switched off": "neutral",
};

/** The backend's words for why a shared account's sign-in details are locked (memberships.STEWARDS_ONLY). */
export const STEWARDS_ONLY = "This person also uses Keevah elsewhere, so only they can change their sign-in details.";
export const NO_DEPARTMENTS = "Choose at least one department, or All departments";
/** An extension as the phone system dials it (backend schemas Extension). */
export const EXTENSION_RE = /^[0-9]{1,15}$/;

/** What the Export switch takes away, and what a department limit takes away (backend/permissions.py effective_caps). */
const EXPORT_CAPS: readonly Capability[] = ["calls.export", "reports.export", "reports.schedule"];
// Caller data requests span every department, so they go with the organisation-wide pages.
const WHOLE_ORGANISATION_CAPS: readonly Capability[] = ["settings.departments", "settings.hours", "callers.data_requests"];

/** The capabilities a role gives once the switches apply, as backend/permissions.py effective_caps works them out. */
export function effectiveCaps(
  caps: readonly Capability[],
  fullAccess: boolean,
  access: { can_read_transcripts: boolean; can_export: boolean; departments: string[] | null; extra_caps?: readonly Capability[] },
): Set<Capability> {
  if (fullAccess) return new Set(caps);
  const out = new Set(withImpliedView([...caps, ...(access.extra_caps ?? []).filter((cap) => EXTRA_CAPS.has(cap))]));
  if (out.has("settings.departments")) out.add("settings.staff"); // editing departments always brings the staff list
  if (!access.can_read_transcripts) out.delete("calls.transcripts");
  if (!access.can_export) for (const cap of EXPORT_CAPS) out.delete(cap);
  if (access.departments !== null) {
    for (const cap of WHOLE_ORGANISATION_CAPS) out.delete(cap);
    if (!(access.extra_caps ?? []).includes("settings.staff")) out.delete("settings.staff"); // the role's, not one given to the person
  }
  return out;
}
