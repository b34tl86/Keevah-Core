import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Metrics } from "@/types/api";

export const metricsKey = ["metrics"] as const;

export const metricsQuery = () =>
  queryOptions({
    queryKey: metricsKey,
    queryFn: ({ signal }) => api.get<Metrics>("/api/metrics", undefined, signal),
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
  });
