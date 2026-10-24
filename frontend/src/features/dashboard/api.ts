import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Metrics } from "@/types/api";

export const metricsKey = ["metrics"] as const;

/** Today's figures; a super admin passes the organisation to scope them to. */
export const metricsQuery = (tenantId?: number | null) =>
  queryOptions({
    queryKey: [...metricsKey, tenantId ?? "mine"],
    queryFn: ({ signal }) => api.get<Metrics>("/api/metrics", tenantId ? { tenant_id: tenantId } : undefined, signal),
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
  });
