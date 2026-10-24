import { queryOptions, useQuery } from "@tanstack/react-query";
import { useAuth } from "@/auth/auth";
import { api } from "@/lib/api";
import type { PbxTestDraft, PbxTestResult, SmtpTestResult, Tenant, TenantCreate, TenantUpdate } from "@/types/api";

export const tenantKeys = {
  all: ["tenants"] as const,
  list: () => ["tenants", "list"] as const,
  detail: (id: number) => ["tenants", "detail", id] as const,
};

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

export const tenantApi = {
  create: (body: TenantCreate) => api.post<Tenant>("/api/tenants", body),
  update: (id: number, body: TenantUpdate) => api.put<Tenant>(`/api/tenants/${id}`, body),
  testPbx: (id: number, draft?: PbxTestDraft) => api.post<PbxTestResult>(`/api/tenants/${id}/test-pbx`, draft),
  testSmtp: (id: number) => api.post<SmtpTestResult>(`/api/tenants/${id}/test-smtp`),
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
