import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckIcon, PhoneIcon } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { callLogKeys, markReturned } from "@/features/call-logs/api";
import { SectionHead } from "@/features/dashboard/SectionHead";
import { useNow } from "@/hooks/use-now";
import { api } from "@/lib/api";
import { dialable, formatPhone } from "@/lib/phone";
import type { HungUpCall } from "@/types/api";

/** Callers who hung up early in the last hour and haven't been rung back; refreshed while the page is open. */
export const hungUpQuery = (tenantId: number | undefined) =>
  queryOptions({
    queryKey: [...callLogKeys.all, "hung-up", tenantId] as const,
    queryFn: ({ signal }) => api.get<HungUpCall[]>("/api/call-logs/hung-up", { tenant_id: tenantId }, signal),
    enabled: tenantId !== undefined,
    refetchInterval: 30_000,
  });

/** "3 min ago", "just now": the hour at most, so minutes are enough. */
export function agoLine(startedAt: string, now: number): string {
  const minutes = Math.max(0, Math.floor((now - Date.parse(`${startedAt.replace(/Z$/, "")}Z`)) / 60_000));
  return minutes < 1 ? "just now" : `${minutes} min ago`;
}

/**
 * Callers who hung up before anyone dealt with them: ring them back, then mark them as handled so they leave the
 * list. Shown only to people who may read the call log; nothing is shown when there is no one to ring back.
 */
export function HungUp({ tenantId }: { tenantId: number | undefined }) {
  const list = useQuery(hungUpQuery(tenantId));
  const now = useNow();
  const client = useQueryClient();
  const handle = useMutation({
    mutationFn: (call: HungUpCall) => markReturned(call.id, true, call.tenant_id),
    onSuccess: () => void client.invalidateQueries({ queryKey: callLogKeys.all }),
    onError: () => void toast.error("Couldn't mark it as handled. Try again."),
  });
  const items = list.data ?? [];
  if (!items.length) return null;

  return (
    <section aria-labelledby="reception-hung-up" className="space-y-2">
      <SectionHead id="reception-hung-up" title="Hung up recently" note={`${items.length} in the last hour`} />
      <ul className="divide-y divide-board-rule overflow-hidden rounded-lg border bg-card">
        {items.map((call) => {
          const tel = dialable(call.caller_id);
          const name = call.caller_name || formatPhone(call.caller_id);
          return (
            <li key={call.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
              <div className="min-w-0 basis-full">
                <p className="truncate font-medium">{name}</p>
                <p className="text-sm text-muted-foreground">
                  {[call.caller_name ? formatPhone(call.caller_id) : null, call.caller_company].filter(Boolean).join(" · ")}
                  {call.caller_name || call.caller_company ? " · " : ""}
                  Hung up {agoLine(call.started_at, now)} after {call.duration_seconds} s
                </p>
              </div>
              {tel && (
                <Button asChild variant="outline" size="sm">
                  <a href={`tel:${tel}`}>
                    <PhoneIcon data-icon="inline-start" aria-hidden="true" />
                    Call back
                  </a>
                </Button>
              )}
              <Button type="button" variant="ghost" size="sm" disabled={handle.isPending} onClick={() => handle.mutate(call)}>
                <CheckIcon data-icon="inline-start" aria-hidden="true" />
                Mark as handled
              </Button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
