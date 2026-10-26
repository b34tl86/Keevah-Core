// Usage: an organisation's calls and minutes per month (admins), and every organisation's with an AI cost
// estimate (super admin). The API enforces who sees what: a viewer gets 403, only a super admin sees cost.
import { queryOptions } from "@tanstack/react-query";
import { api, toQueryString } from "@/lib/api";
import type { CostRates, CostRatesUpdate, OrganisationUsage, PlatformUsage } from "@/types/api";

export const usageKeys = {
  all: ["usage"] as const,
  /** An admin's own organisation ("own"), or the one a super admin chose. */
  organisation: (tenantId: number | null) => ["usage", "organisation", tenantId ?? "own"] as const,
  /** A chosen month, or "current": none asked for, so the API's own this month. */
  platform: (month: string | null) => ["usage", "platform", month ?? "current"] as const,
  rates: ["usage", "ai-cost-rates"] as const,
};

/** Pass the chosen organisation for a super admin (the API wants it); null for an admin's own. */
export const organisationUsageQuery = (tenantId: number | null) =>
  queryOptions({
    queryKey: usageKeys.organisation(tenantId),
    queryFn: ({ signal }) => api.get<OrganisationUsage>("/api/usage", { tenant_id: tenantId }, signal),
  });

/**
 * Every organisation's usage for `month`; with null the API picks this month (the month in UTC+14, as the rates
 * see it) and names it in the answer's `month`.
 */
export const platformUsageQuery = (month: string | null) =>
  queryOptions({
    queryKey: usageKeys.platform(month),
    queryFn: ({ signal }) => api.get<PlatformUsage>("/api/system/usage", { month }, signal),
  });

export const costRatesQuery = () =>
  queryOptions({
    queryKey: usageKeys.rates,
    queryFn: ({ signal }) => api.get<CostRates>("/api/system/ai-cost-rates", undefined, signal),
    staleTime: 0, // the form starts from the saved rates
  });

/**
 * The month's table as a CSV file (null: the API's this month): a plain same-origin link, so the browser downloads
 * it with the session.
 */
export const usageCsvUrl = (month: string | null) => `/api/system/usage${toQueryString({ month, format: "csv" })}`;

export const usageApi = {
  /** Applies from this month on; earlier months keep the rates they had. */
  saveRates: (body: CostRatesUpdate) => api.put<CostRates>("/api/system/ai-cost-rates", body),
};
