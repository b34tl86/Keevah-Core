import { queryOptions } from "@tanstack/react-query";
import type { BoardRow } from "@/features/board/api";
import { callLogKeys, callLogsQuery } from "@/features/call-logs/api";
import { api, request } from "@/lib/api";
import type { LiveCall, LiveCallOptions, MeetingChoices } from "@/types/api";
import { isPreset, type PeriodParams } from "./period";

/** How many calls "Recent calls" lists. */
export const RECENT_LIMIT = 20;

/** The latest calls: one organisation's, or (a super admin with no scope) everyone's. */
export const recentCallsQuery = (scope: { tenant_id?: number }) => callLogsQuery(scope, 1, RECENT_LIMIT);

// ---------------------------------------------------------------- the dashboard (GET /api/dashboard)

/** backend/services/dashboard_stats.py */
export interface Totals {
  calls: number;
  /** The receptionist dealt with it: answered, put through or took a message. */
  handled: number;
  /** Hung up before being helped. */
  abandoned: number;
  seconds: number;
  average_seconds: number;
}

export interface Outcomes {
  completed: number;
  transferred: number;
  voicemail: number;
  abandoned: number;
}

export interface Bucket {
  index: number;
  /** "09" for an hour, "2026-10-20" for a day. */
  label: string;
  /** Organisation id (as a string: JSON object keys) -> calls; organisations with none are left out. */
  counts: Record<string, number>;
  /** All organisations in view, for the headline tiles' sparklines. */
  handled: number;
  abandoned: number;
  seconds: number;
}

export interface OrgStats {
  tenant_id: number;
  totals: Totals;
  /** Calls that arrived while the organisation was closed; null when it has no opening hours. */
  after_hours: number | null;
  /** Calls that ended in a message (voicemail). */
  messages: number;
}

export interface Stats {
  granularity: "hour" | "day";
  first_day: string;
  last_day: string;
  days: number;
  includes_today: boolean;
  totals: Totals;
  previous: Totals;
  /** (now - before) / before; null when there was nothing before. */
  change: Record<keyof Totals, number | null>;
  outcomes: Outcomes;
  buckets: Bucket[];
  /** Busiest first; every organisation in view. */
  organisations: OrgStats[];
  /** Calls by weekday (Monday first) and local hour, 7 x 24; empty for a single date. */
  by_weekday_hour: number[][];
  /** What callers wanted: intent ("none" when unrecorded) -> calls. */
  intents: Record<string, number>;
  /** Put through to staff: department name (or "ext 1001") -> calls. */
  departments: Record<string, number>;
  /** Put through to a person asked for by name: their name -> calls. */
  people: Record<string, number>;
}

export interface DashboardData {
  stats: Stats;
  board: BoardRow[];
  live_calls: number;
  server_status_visible: boolean;
}

/** backend/services/dashboard_status.py; `detail` is null for client staff (the state only). */
export interface StatusItem {
  name: string;
  label: string;
  status: "ok" | "warning" | "error" | "not_configured";
  detail: string | null;
}

export interface StatusPanel {
  checked_at: string;
  items: StatusItem[];
}

export const dashboardKeys = { all: ["dashboard"] as const };

/** The group (no tenantId, super admin) or one organisation, for the chosen dates. */
export const dashboardQuery = (period: PeriodParams, tenantId?: number | null) =>
  queryOptions({
    queryKey: [...dashboardKeys.all, "data", period, tenantId ?? "all"],
    queryFn: ({ signal }) =>
      api.get<DashboardData>(
        "/api/dashboard",
        { ...(isPreset(period) ? { range: period.range } : { from: period.from, to: period.to }), tenant_id: tenantId },
        signal,
      ),
    refetchInterval: 60_000,
    refetchIntervalInBackground: false,
  });

export const dashboardStatusQuery = (enabled: boolean) =>
  queryOptions({
    queryKey: [...dashboardKeys.all, "status"],
    queryFn: ({ signal }) => api.get<StatusPanel>("/api/dashboard/status", undefined, signal),
    enabled,
    refetchInterval: 60_000,
    refetchIntervalInBackground: false,
  });

// ---------------------------------------------------------------- messages to return (GET /api/call-logs/messages)

/** backend/schemas/call_log.py MessageOut: a call that ended in a message nobody has marked as returned. */
export interface Message {
  id: number;
  tenant_id: number;
  caller_id: string;
  caller_name: string | null;
  caller_company: string | null;
  callback_number: string | null;
  voicemail_message: string | null;
  started_at: string;
}

export interface MessagePage {
  items: Message[];
  /** Every unreturned message in scope, not just the ones listed. */
  total: number;
}

/**
 * The newest `limit` messages to return: one organisation's, or (a super admin with no scope) everyone's.
 * Keyed under the call logs, so a call ending or a call marked returned refreshes it with them.
 */
export const messagesQuery = (scope: { tenant_id?: number }, limit: number, offset = 0) =>
  queryOptions({
    queryKey: [...callLogKeys.all, "messages", scope, limit, offset],
    queryFn: ({ signal }) => api.get<MessagePage>("/api/call-logs/messages", { ...scope, limit, offset }, signal),
  });

// ---------------------------------------------------------------- acting on a call in progress (#16, #17)

/** What the signed-in person may do with a call in progress in this organisation, and their own extension there. */
export const liveCallOptionsQuery = (tenantId: number) =>
  queryOptions({
    queryKey: ["live-call-options", tenantId] as const,
    queryFn: ({ signal }) => api.get<LiveCallOptions>("/api/live-calls/options", { tenant_id: tenantId }, signal),
    staleTime: 60_000,
  });

// ---------------------------------------------------------------- meetings: bringing people into a call (#57)

/** Who can be added to a meeting in this organisation. */
export const meetingChoicesQuery = (tenantId: number) =>
  queryOptions({
    queryKey: ["meeting-choices", tenantId] as const,
    queryFn: ({ signal }) => api.get<MeetingChoices>("/api/live-calls/meeting-choices", { tenant_id: tenantId }, signal),
    staleTime: 30_000,
  });

/** The backend may wait up to twice the ring time plus a couple of minutes for a person to answer. */
const ADD_TIMEOUT_MS = 400_000;
const ACT_TIMEOUT_MS = 30_000;
/** Keeva's leg and her Live session have to come up before the backend answers (up to a minute). */
const NOTES_TIMEOUT_MS = 70_000;

export type MeetingWho = { kind: "staff"; name: string } | { kind: "department"; department: string } | { kind: "outside"; number: string };
/** Take notes, ticked in Add someone: sent only when ticked (and a call that isn't a meeting yet). */
export type MeetingAdd = MeetingWho & { notes?: true };

export interface AddResult {
  result: "added" | "no_answer" | "declined" | "host_no_answer";
  label: string;
  /** Present when Take notes was ticked. */
  notes?: "started" | "failed";
}

const meetingPath = (call: Pick<LiveCall, "call_uuid">, rest: string) => `/api/live-calls/${encodeURIComponent(call.call_uuid)}/meeting/${rest}`;

export const addToMeeting = (call: Pick<LiveCall, "call_uuid" | "tenant_id">, who: MeetingAdd) =>
  request<AddResult>(meetingPath(call, "people"), { method: "POST", body: who, query: { tenant_id: call.tenant_id }, timeoutMs: ADD_TIMEOUT_MS });

export const dropFromMeeting = (call: Pick<LiveCall, "call_uuid" | "tenant_id">, personId: string) =>
  request<{ result: string }>(meetingPath(call, `people/${encodeURIComponent(personId)}`), {
    method: "DELETE",
    query: { tenant_id: call.tenant_id },
    timeoutMs: ACT_TIMEOUT_MS,
  });

export const leaveMeeting = (call: Pick<LiveCall, "call_uuid" | "tenant_id">) =>
  request<{ result: string }>(meetingPath(call, "leave"), { method: "POST", query: { tenant_id: call.tenant_id }, timeoutMs: ACT_TIMEOUT_MS });

export const endMeeting = (call: Pick<LiveCall, "call_uuid" | "tenant_id">) =>
  request<{ result: string }>(meetingPath(call, "end"), { method: "POST", query: { tenant_id: call.tenant_id }, timeoutMs: ACT_TIMEOUT_MS });

export const setMeetingNotes = (call: Pick<LiveCall, "call_uuid" | "tenant_id">, on: boolean) =>
  request<{ result: string }>(meetingPath(call, "notes"), { method: "POST", body: { on }, query: { tenant_id: call.tenant_id }, timeoutMs: NOTES_TIMEOUT_MS });
