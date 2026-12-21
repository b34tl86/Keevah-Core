import { queryOptions } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { LiveCallContext } from "@/types/api";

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
