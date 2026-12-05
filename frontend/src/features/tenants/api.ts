import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAuth } from "@/auth/auth";
import { api, request } from "@/lib/api";
import type {
  AiNotice,
  HistoryCleared,
  PbxTestDraft,
  PbxTestResult,
  ReturnCallStatus,
  RecognitionTest,
  RecognitionTestResult,
  SmtpTestResult,
  Tenant,
  TenantCreate,
  TenantUpdate,
} from "@/types/api";

export const tenantKeys = {
  all: ["tenants"] as const,
  list: () => ["tenants", "list"] as const,
  detail: (id: number) => ["tenants", "detail", id] as const,
  notice: (id: number) => ["tenants", "ai-notice", id] as const,
  returnCalls: (id: number) => ["tenants", "return-calls", id] as const,
};

// Recording a wording can take Gemini up to 20 seconds; leave room beyond the usual 15.
const NOTICE_PREVIEW_TIMEOUT_MS = 45_000;
// Erasing a busy organisation's years of calls can outlast the usual 15 seconds; giving up early would report a
// failure while the server carries on erasing.
const ERASE_TIMEOUT_MS = 60_000;

/** Super admin only. */
export const tenantsQuery = () =>
  queryOptions({
    queryKey: tenantKeys.list(),
    queryFn: ({ signal }) => api.get<Tenant[]>("/api/tenants", undefined, signal),
  });

export const tenantQuery = (id: number) =>
  queryOptions({
    queryKey: tenantKeys.detail(id),
    queryFn: ({ signal }) => api.get<Tenant>(`/api/tenants/${id}`, undefined, signal),
    staleTime: 0, // settings forms always start from the server's current values
  });

/** What callers hear first: the words, whether they're the standard ones, and whether the recording is ready. */
export const aiNoticeQuery = (id: number) =>
  queryOptions({
    queryKey: tenantKeys.notice(id),
    queryFn: ({ signal }) => api.get<AiNotice>(`/api/tenants/${id}/ai-notice`, undefined, signal),
    staleTime: 0,
  });

/** The return-call connection's state; only worth asking once the setting is on. */
export const returnCallsQuery = (id: number) =>
  queryOptions({
    queryKey: tenantKeys.returnCalls(id),
    queryFn: ({ signal }) => api.get<ReturnCallStatus>(`/api/tenants/${id}/return-calls`, undefined, signal),
    staleTime: 0,
    // Watch it come up (or go down) without a reload.
    refetchInterval: (query) => (["connecting", "reconnecting"].includes(query.state.data?.state ?? "") ? 4000 : false),
  });

export const tenantApi = {
  create: (body: TenantCreate) => api.post<Tenant>("/api/tenants", body),
  update: (id: number, body: TenantUpdate) => api.put<Tenant>(`/api/tenants/${id}`, body),
  testPbx: (id: number, draft?: PbxTestDraft) => api.post<PbxTestResult>(`/api/tenants/${id}/test-pbx`, draft),
  /** Asks the telephony service to connect to the phone system again; answers with the state it's in now. */
  reconnectReturnCalls: (id: number) => api.post<ReturnCallStatus>(`/api/tenants/${id}/return-calls/reconnect`),
  testSmtp: (id: number) => api.post<SmtpTestResult>(`/api/tenants/${id}/test-smtp`),
  /** The notice spoken with this wording (null: the standard one), as WAV bytes. Nothing is saved. */
  previewNotice: (id: number, template: string | null) =>
    api.postForBytes(`/api/tenants/${id}/ai-notice/preview`, { template }, NOTICE_PREVIEW_TIMEOUT_MS),
  /**
   * Sets or changes a saved staff member's dial-out PIN (4 to 6 digits). The PIN goes in the body only, never in an
   * address. 422 on "pin" (too short, too easy) or "name" (not on the saved staff list).
   */
  setStaffPin: (id: number, name: string, pin: string) => api.put<void>(`/api/tenants/${id}/staff-pins`, { name, pin }),
  /** Who a call from this caller ID would be greeted as, by the telephony service's own match. */
  testRecognition: (id: number, body: RecognitionTest) =>
    api.post<RecognitionTestResult>(`/api/tenants/${id}/staff-recognition/test`, body),
  /** Removes their PIN, so they can't dial out. 204 even when there was none. */
  removeStaffPin: (id: number, name: string) => api.delete(`/api/tenants/${id}/staff-pins/${encodeURIComponent(name)}`),
  /** Erases its calls, questions, usage figures and test calls for good; settings, users and knowledge stay. */
  clearHistory: (id: number, confirmName: string) =>
    request<HistoryCleared>(`/api/tenants/${id}/clear-history`, {
      method: "POST",
      body: { confirm_name: confirmName },
      timeoutMs: ERASE_TIMEOUT_MS,
    }),
  /** Erases the organisation and everything about it, for good. Only once it is switched off (409 otherwise). */
  remove: (id: number, confirmName: string) =>
    request<void>(`/api/tenants/${id}/remove`, {
      method: "POST",
      body: { confirm_name: confirmName },
      timeoutMs: ERASE_TIMEOUT_MS,
    }),
};

/** id -> time zone, for the same people as useTenantNames (super admins; empty for everyone else). */
export function useTenantZones(): Map<number, string> {
  const { user } = useAuth();
  const { data } = useQuery({ ...tenantsQuery(), enabled: Boolean(user?.is_super_admin), staleTime: 5 * 60_000 });
  return new Map((data ?? []).map((t) => [t.id, t.time_zone || "UTC"]));
}

/**
 * id -> name for showing an "Organisation" column. Only super admins see more than one
 * organisation (and only they may list them); for everyone else this returns an empty map.
 */
export function useTenantNames(): Map<number, string> {
  const { user } = useAuth();
  const isSuper = Boolean(user?.is_super_admin);
  const { data } = useQuery({ ...tenantsQuery(), enabled: isSuper, staleTime: 5 * 60_000 });
  return new Map((data ?? []).map((t) => [t.id, t.name]));
}
