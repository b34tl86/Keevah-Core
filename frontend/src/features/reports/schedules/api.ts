// The scheduled report emails API (backend/routers/report_schedules.py, and /auth/report-emails for recipients).
import { queryOptions } from "@tanstack/react-query";
import { api, type Query } from "@/lib/api";
import type { RecipientOptions, ReportEmail, Schedule, ScheduleChange, ScheduleCreate } from "./types";

const BASE = "/api/report-schedules";
/** While a send-now waits for the server, ask again this often. */
export const PENDING_REFETCH_MS = 30_000;

export const scheduleKeys = {
  all: ["reports", "schedules"] as const,
  list: (templateId: number, tenantId: number | null) => ["reports", "schedules", "list", templateId, tenantId] as const,
  recipients: (templateId: number, tenantId: number | null) =>
    ["reports", "schedules", "recipients", templateId, tenantId] as const,
  emails: ["reports", "schedules", "emails"] as const,
};

/** Unnamed, the request names the tab's own organisation (withOrganisation). */
const tenantQuery = (tenantId: number | null, extra?: Query): Query | undefined =>
  tenantId === null && !extra ? undefined : { ...extra, ...(tenantId === null ? {} : { tenant_id: tenantId }) };

export const schedulesQuery = (templateId: number, tenantId: number | null = null) =>
  queryOptions({
    queryKey: scheduleKeys.list(templateId, tenantId),
    queryFn: ({ signal }) => api.get<Schedule[]>(BASE, tenantQuery(tenantId, { template_id: templateId }), signal),
    refetchInterval: (query) => (query.state.data?.some((s) => s.send_now_pending) ? PENDING_REFETCH_MS : false),
  });

export const recipientsQuery = (templateId: number, tenantId: number | null = null) =>
  queryOptions({
    queryKey: scheduleKeys.recipients(templateId, tenantId),
    queryFn: ({ signal }) =>
      api.get<RecipientOptions>(`${BASE}/recipients`, tenantQuery(tenantId, { template_id: templateId }), signal),
  });

export const createSchedule = (body: ScheduleCreate, tenantId: number | null = null) =>
  api.post<Schedule>(BASE, body, tenantQuery(tenantId));

export const changeSchedule = (id: number, body: ScheduleChange, tenantId: number | null = null) =>
  api.put<Schedule>(`${BASE}/${id}`, body, tenantQuery(tenantId));

export const pauseSchedule = (id: number, tenantId: number | null = null) =>
  api.post<Schedule>(`${BASE}/${id}/pause`, undefined, tenantQuery(tenantId));

export const resumeSchedule = (id: number, tenantId: number | null = null) =>
  api.post<Schedule>(`${BASE}/${id}/resume`, undefined, tenantQuery(tenantId));

export const sendScheduleNow = (id: number, tenantId: number | null = null) =>
  api.post<{ queued: boolean }>(`${BASE}/${id}/send-now`, undefined, tenantQuery(tenantId));

export const deleteSchedule = (id: number, tenantId: number | null = null) =>
  api.delete(`${BASE}/${id}`, tenantQuery(tenantId));

/** The schedules, in any organisation, that send to the signed-in person. */
export const reportEmailsQuery = () =>
  queryOptions({
    queryKey: scheduleKeys.emails,
    queryFn: ({ signal }) => api.get<ReportEmail[]>("/auth/report-emails", undefined, signal),
  });

export const stopReportEmail = (id: number) => api.delete(`/auth/report-emails/${id}`);
