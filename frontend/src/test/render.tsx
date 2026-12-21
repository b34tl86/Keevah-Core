// Test helpers: render a route tree with every app provider, as a chosen user.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { createMemoryRouter, RouterProvider, type RouteObject } from "react-router";
import { AuthProvider, ME_KEY } from "@/auth/auth";
import { ConfirmProvider } from "@/components/common/confirm";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Account, CallLog, CallLogDetail, Me, MemberRole, Tenant } from "@/types/api";
import { capsFor } from "./caps";

const NAMES: Record<string, string> = {
  super_admin: "Sam Super",
  owner: "Olive Owner",
  admin: "Ada Admin",
  manager: "Mo Manager",
  receptionist: "Rae Reception",
  staff: "Vic Viewer",
  viewer: "Vic Viewer",
};

const ROLE_NAMES: Record<MemberRole, string> = {
  owner: "Owner",
  admin: "Admin",
  manager: "Manager",
  receptionist: "Receptionist",
  staff: "Staff",
};

/**
 * The signed-in person. A member gets one membership, in organisation 7 ("Acme Corp"), with their role's default
 * capabilities; "viewer" means Staff (the old name, until the legacy role goes). Pass `memberships` and `active`
 * as overrides for anything else.
 */
export function makeMe(role: MemberRole | "super_admin" | "viewer" = "admin", overrides: Partial<Me> = {}): Me {
  const base = {
    id: 1,
    email: `${role}@example.com`,
    full_name: NAMES[role] ?? "Pat Person",
    time_zone: "UTC",
    phone: null,
  };
  if (role === "super_admin") {
    return {
      ...base,
      is_super_admin: true,
      memberships: [],
      active: null,
      role: "super_admin",
      tenant_id: null,
      tenant_name: null,
      ...overrides,
    };
  }
  const memberRole: MemberRole = role === "viewer" ? "staff" : role;
  // An older test naming the organisation through the legacy fields names it everywhere.
  const tenantId = overrides.tenant_id ?? 7;
  const tenantName = overrides.tenant_name ?? "Acme Corp";
  const zone = overrides.time_zone ?? "UTC";
  return {
    ...base,
    is_super_admin: false,
    memberships: [{ tenant_id: tenantId, tenant_name: tenantName, role: memberRole, role_name: ROLE_NAMES[memberRole], time_zone: zone, extension: null }],
    active: {
      tenant_id: tenantId,
      tenant_name: tenantName,
      role: memberRole,
      role_name: ROLE_NAMES[memberRole],
      time_zone: zone,
      extension: null,
      capabilities: capsFor(memberRole),
      departments: null,
      appointments_enabled: true,
      branding: null,
    },
    role: memberRole === "owner" || memberRole === "admin" ? "admin" : "viewer",
    tenant_id: tenantId,
    tenant_name: tenantName,
    ...overrides,
  };
}

export function makeCallLog(overrides: Partial<CallLog> = {}): CallLog {
  return {
    id: 101,
    tenant_id: 7,
    call_uuid: "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60",
    caller_id: "+971501234567",
    caller_name: "Alice Wong",
    caller_company: "Wong Trading",
    reference_number: "INV-221",
    intent_detected: "billing_dispute",
    disposition: "completed",
    duration_seconds: 192,
    started_at: "2026-10-23T10:02:00",
    ended_at: "2026-10-23T10:05:12",
    transferred_to_extension: null,
    transfer_warm: false,
    transfer_attempts: [],
    returned_at: null,
    is_test: false,
    languages: null,
    callback_number: null,
    kind: "call",
    meeting: null,
    created_at: "2026-10-23T10:05:20",
    ...overrides,
  };
}

export function makeCallLogDetail(overrides: Partial<CallLogDetail> = {}): CallLogDetail {
  return {
    ...makeCallLog(),
    ai_summary: "Caller disputed invoice INV-221 and asked for a callback.",
    action_items: ["Call Alice back before 5pm"],
    callback_number: "+971501234567",
    voicemail_message: null,
    receptionist_name: "Sarah",
    transcripts: [
      { speaker: "ai", text: "Good morning, Acme Corp, how can I help?", timestamp_ms: 0 },
      { speaker: "caller", text: "Hi, I have a question about my invoice.", timestamp_ms: 3500 },
    ],
    ...overrides,
  };
}

export function makeAccount(overrides: Partial<Account> = {}): Account {
  return {
    id: 5,
    email: "ana@harbourline.test",
    full_name: "Ana Kaya",
    phone: null,
    is_super_admin: false,
    is_active: true,
    two_step_enabled: false,
    created_at: "2026-10-01T09:00:00",
    last_login_at: "2026-10-22T08:30:00",
    organisations: 2,
    ...overrides,
  };
}

export function makeTenant(overrides: Partial<Tenant> = {}): Tenant {
  return {
    id: 7,
    name: "Acme Corp",
    subdomain: "acme",
    pbx_host: "10.0.0.5",
    pbx_port: 5038,
    ami_username: "aiuser",
    ai_persona_prompt: "You are the receptionist for Acme Corp.",
    ai_voice: "Aoede",
    receptionist_name: null,
    ai_notice_template: null,
    ai_notice_enabled: true,
    time_zone: "UTC",
    opening_hours: null,
    retention_days: null,
    activity_view_days: 365,
    ring_seconds: 25,
    max_call_minutes: 30,
    silence_prompt_seconds: 15,
    silence_hangup_seconds: 30,
    wait_amber_seconds: 30,
    wait_red_seconds: 60,
    noise_reduction: true,
    english_summaries: true,
    ai_fallback_extension: "100",
    department_extensions: { billing: "1001", support: "1002" },
    department_options: {},
    staff_directory: [],
    dial_out_enabled: false,
    outside_line_prefix: "",
    staff_with_pin: [],
    notification_email: null,
    email_trigger: "all",
    email_include_transcript: false,
    // Wired to Keevah's Asterisk, as a set-up organisation is.
    asterisk_trunk: "acme-pbx",
    asterisk_context: "from-acme",
    is_active: true,
    show_server_status: false,
    appointments_enabled: true,
    branding_allowed: false,
    created_at: "2026-09-01T09:00:00",
    ...overrides,
  };
}

export function renderRoutes(
  routes: RouteObject[],
  {
    path = "/",
    me = makeMe(),
    queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
    }),
  }: {
    path?: string;
    me?: Me | null;
    /** The app's own createQueryClient() when a test depends on its defaults (a 30 s staleTime). */
    queryClient?: QueryClient;
  } = {},
) {
  queryClient.setQueryData(ME_KEY, me);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const utils = render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <TooltipProvider>
          <ConfirmProvider>
            <RouterProvider router={router} />
            <Toaster />
          </ConfirmProvider>
        </TooltipProvider>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...utils, router, queryClient, user: userEvent.setup() };
}

/** Render a single page element at `path` (no shell). */
export function renderPage(element: ReactElement, options: { path?: string; route?: string; me?: Me | null } = {}) {
  const { route = "*", ...rest } = options;
  return renderRoutes([{ path: route, element }, { path: "/login", element: <p>Login page</p> }], rest);
}
