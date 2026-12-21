import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { withActiveOrg } from "@/auth/active-org";
import { api, toQueryString, type Query } from "@/lib/api";

export type AuditOutcome = "success" | "failure" | "denied" | "skipped";
export type AuditCategory = "signins" | "calls" | "messages" | "exports" | "users" | "settings";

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
  person?: number;
  call?: number;
  /** YYYY-MM-DD */
  date_from?: string;
  date_to?: string;
  page: number;
}

export interface AuditPerson {
  user_id: number;
  email: string;
  name: string;
  last_sign_in: string | null;
  last_active: string | null;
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

/** The CSV of every line the filters match: a plain download link, as the Call logs export is. */
export const auditExportUrl = (filters: Omit<AuditFilters, "page">) =>
  withActiveOrg(`/api/audit-events/export${toQueryString({ ...filters })}`);

export const personQuery = (userId: number) =>
  queryOptions({
    queryKey: [...auditKeys.all, "person", userId] as const,
    queryFn: ({ signal }) => api.get<AuditPerson>(`/api/audit-events/people/${userId}`, undefined, signal),
  });
