import { queryOptions } from "@tanstack/react-query";
import type { BoardRow } from "@/features/board/api";
import { api } from "@/lib/api";
import type { Metrics } from "@/types/api";
import { isPreset, type PeriodParams } from "./period";

export const metricsKey = ["metrics"] as const;

/** Today's figures; a super admin passes the organisation to scope them to. */
export const metricsQuery = (tenantId?: number | null) =>
  queryOptions({
    queryKey: [...metricsKey, tenantId ?? "mine"],
    queryFn: ({ signal }) => api.get<Metrics>("/api/metrics", tenantId ? { tenant_id: tenantId } : undefined, signal),
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
  });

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
}

export interface OrgStats {
  tenant_id: number;
  totals: Totals;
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
