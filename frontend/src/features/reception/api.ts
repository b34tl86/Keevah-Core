import { queryOptions, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { useAuth } from "@/auth/auth";
import { api } from "@/lib/api";
import type { LiveCall, LiveCallContext } from "@/types/api";

/** What is known about each caller on a live call, by call id. Refreshed while the page is open: a call that
 * arrives between two refreshes shows its caller as soon as the next one lands. */
export const liveContextQuery = (tenantId: number | undefined) =>
  queryOptions({
    queryKey: ["live-call-context", tenantId] as const,
    queryFn: ({ signal }) =>
      api.get<Record<string, LiveCallContext>>("/api/live-calls/context", { tenant_id: tenantId }, signal),
    enabled: tenantId !== undefined,
    refetchInterval: 15_000,
  });

/** The calls with each saved contact's company filled in (`contact_company`). Asks for the context only while the
 * caller using it is mounted and a call is live, and shares Reception's query, so nothing is fetched twice. */
export function withContactCompanies(calls: LiveCall[], context: Record<string, LiveCallContext> | undefined): LiveCall[] {
  if (!context) return calls;
  return calls.map((c) => {
    const company = context[c.call_uuid]?.contact_company;
    return company ? { ...c, contact_company: company } : c;
  });
}

export function useCallsWithCompanies(calls: LiveCall[]): LiveCall[] {
  const { user } = useAuth();
  const tenantId = user?.active?.tenant_id;
  const context = useQuery({ ...liveContextQuery(tenantId), enabled: tenantId !== undefined && calls.length > 0 });
  return useMemo(() => withContactCompanies(calls, context.data), [calls, context.data]);
}

/** How a caller is described on the card: "Saved contact · 3 calls this week · 1 message not returned"; null when
 * nothing is known. */
export function contextLine(context: LiveCallContext | undefined): string | null {
  if (!context) return null;
  const parts: string[] = [];
  if (context.contact_name) {
    parts.push(`Saved as ${context.contact_name}${context.contact_company ? `, ${context.contact_company}` : ""}`);
  }
  if (context.calls_this_week) {
    parts.push(
      context.calls_this_week === 1 ? "Called once this week" : `Called ${context.calls_this_week} times this week`,
    );
  }
  if (context.open_messages) {
    parts.push(
      context.open_messages === 1 ? "1 message not returned" : `${context.open_messages} messages not returned`,
    );
  }
  return parts.length ? parts.join(" · ") : null;
}
