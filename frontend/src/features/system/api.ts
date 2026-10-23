import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";

export type CheckStatus = "ok" | "warning" | "error" | "not_configured";

export interface HealthCheck {
  name: string;
  label: string;
  status: CheckStatus;
  detail: string;
}

export interface SystemStatus {
  version: string;
  environment: "development" | "production";
  live_model: string;
  summary_model: string;
  checks: HealthCheck[];
}

export interface SecurityPolicy {
  lockout_threshold: number;
  lockout_minutes: number;
}

export type ExternalCheck = "gemini" | "asterisk";

export const systemKeys = {
  status: ["system", "status"] as const,
  policy: ["system", "security-policy"] as const,
};

/** Super admins only. Local checks run on every load, so the page never shows a stale "OK". */
export const systemStatusQuery = () =>
  queryOptions({
    queryKey: systemKeys.status,
    queryFn: ({ signal }) => api.get<SystemStatus>("/api/system/status", undefined, signal),
    staleTime: 0,
  });

export const securityPolicyQuery = () =>
  queryOptions({
    queryKey: systemKeys.policy,
    queryFn: ({ signal }) => api.get<SecurityPolicy>("/api/system/security-policy", undefined, signal),
  });

export const systemApi = {
  /** Calls an outside service (seconds, uses quota), so it only runs when asked. */
  runCheck: (target: ExternalCheck) => api.post<{ checks: HealthCheck[] }>(`/api/system/checks/${target}`),
  savePolicy: (body: SecurityPolicy) => api.put<SecurityPolicy>("/api/system/security-policy", body),
};
