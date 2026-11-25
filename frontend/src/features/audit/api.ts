import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, type Query } from "@/lib/api";

export type AuditOutcome = "success" | "failure" | "denied";
export type AuditCategory = "auth" | "user" | "call_logs" | "settings" | "tenant" | "reports";

export interface AuditEvent {
  id: number;
  created_at: string;
  action: string;
  outcome: AuditOutcome;
  actor_id: number | null;
  actor_email: string | null;
  tenant_id: number | null;
  subject: string | null;
  target_type: string | null;
  target_id: string | null;
  ip: string | null;
  details: Record<string, unknown>;
}

export interface AuditPage {
  items: AuditEvent[];
  total: number;
  page: number;
  page_size: number;
}

export interface AuditFilters {
  category?: AuditCategory;
  outcome?: AuditOutcome;
  actor?: string;
  page: number;
}

export const AUDIT_PAGE_SIZE = 50;

export const auditKeys = { all: ["audit-events"] as const };

/** Admins get their own organisation's events; super admins get everything (the API enforces both). */
export const auditQuery = (filters: AuditFilters) =>
  queryOptions({
    queryKey: [...auditKeys.all, filters] as const,
    queryFn: ({ signal }) =>
      api.get<AuditPage>("/api/audit-events", { ...filters, page_size: AUDIT_PAGE_SIZE } as Query, signal),
    placeholderData: keepPreviousData,
  });
