import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAuth } from "@/auth/auth";
import { api } from "@/lib/api";
import type {
  AiNotice,
  PbxTestDraft,
  PbxTestResult,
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
};

// Recording a wording can take Gemini up to 20 seconds; leave room beyond the usual 15.
const NOTICE_PREVIEW_TIMEOUT_MS = 45_000;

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

export const tenantApi = {
  create: (body: TenantCreate) => api.post<Tenant>("/api/tenants", body),
  update: (id: number, body: TenantUpdate) => api.put<Tenant>(`/api/tenants/${id}`, body),
  testPbx: (id: number, draft?: PbxTestDraft) => api.post<PbxTestResult>(`/api/tenants/${id}/test-pbx`, draft),
  testSmtp: (id: number) => api.post<SmtpTestResult>(`/api/tenants/${id}/test-smtp`),
  /** The notice spoken with this wording (null: the standard one), as WAV bytes. Nothing is saved. */
  previewNotice: (id: number, template: string | null) =>
    api.postForBytes(`/api/tenants/${id}/ai-notice/preview`, { template }, NOTICE_PREVIEW_TIMEOUT_MS),
};

/**
 * id -> name for showing an "Organisation" column. Only super admins see more than one
 * organisation (and only they may list them); for everyone else this returns an empty map.
 */
export function useTenantNames(): Map<number, string> {
  const { user } = useAuth();
  const isSuper = user?.role === "super_admin";
  const { data } = useQuery({ ...tenantsQuery(), enabled: isSuper, staleTime: 5 * 60_000 });
  return new Map((data ?? []).map((t) => [t.id, t.name]));
}
