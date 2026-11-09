import { useQuery } from "@tanstack/react-query";
import { ArrowRightIcon, PhoneOffIcon } from "lucide-react";
import { Link } from "react-router";
import { useUser } from "@/auth/auth";
import { DispositionBadge, TestBadge } from "@/components/common/badges";
import { DurationBar } from "@/components/common/DurationBar";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useNow } from "@/hooks/use-now";
import { callReasonLabel } from "@/lib/callReasons";
import { clockIn, dayLineIn, parseUtc, zoneLabel } from "@/lib/format";
import { formatPhone } from "@/lib/phone";
import { RECENT_LIMIT, recentCallsQuery } from "./api";
import { SectionHead } from "./SectionHead";

/** One organisation's latest calls, each opening its record. */
export function RecentCalls({
  scope,
  zone,
  settingsLink,
}: {
  scope: { tenant_id?: number };
  /** The organisation's time zone: times read on its own clock. */
  zone?: string;
  /** Where to check the PBX connection; null for someone who can't change it. */
  settingsLink: string | null;
}) {
  const user = useUser();
  const now = useNow();
  const recent = useQuery(recentCallsQuery(scope));
  const allLink = scope.tenant_id ? `/call-logs?tenant_id=${scope.tenant_id}` : "/call-logs";

  return (
    <section aria-labelledby="recent-calls-title" className="min-w-0 space-y-3">
      <SectionHead id="recent-calls-title" title="Recent calls" note={`the last ${RECENT_LIMIT}`}>
        <Link to={allLink} className="inline-flex items-center gap-1 text-sm font-medium">
          All calls
          <ArrowRightIcon className="size-3.5" aria-hidden="true" />
        </Link>
      </SectionHead>
      <div className="overflow-hidden rounded-md border bg-card">
        {recent.isPending ? (
          <div className="space-y-3 p-4" aria-hidden="true">
            {Array.from({ length: 5 }, (_, i) => (
              <Skeleton key={i} className="h-8 w-full" />
            ))}
          </div>
        ) : recent.isError ? (
          <ErrorState error={recent.error} onRetry={() => void recent.refetch()} />
        ) : recent.data.items.length === 0 ? (
          <EmptyState
            icon={PhoneOffIcon}
            title="No calls yet"
            description={
              settingsLink ? (
                <>
                  Once your PBX routes calls to the AI receptionist they'll be listed here.{" "}
                  <Link to={settingsLink}>Check the PBX connection</Link>.
                </>
              ) : (
                "Once the PBX routes calls to the AI receptionist they'll be listed here."
              )
            }
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Time ({zone ? clockIn(zone, now).zone : zoneLabel()})</TableHead>
                <TableHead>Caller</TableHead>
                <TableHead>Outcome</TableHead>
                <TableHead className="text-right">Duration</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {recent.data.items.map((log) => (
                <TableRow key={log.id} className="relative">
                  <TableCell className="text-muted-foreground tabular-nums">
                    <CallTime startedAt={log.started_at} zone={zone ?? user.time_zone ?? "UTC"} now={now} />
                  </TableCell>
                  <TableCell className="max-w-56">
                    {/* Stretched link: the whole row opens the call. */}
                    <Link
                      to={`/call-logs/${log.id}`}
                      className="block truncate font-medium after:absolute after:inset-0 focus-visible:outline-none"
                    >
                      {log.caller_name || formatPhone(log.caller_id)}
                    </Link>
                    {(log.caller_company || log.caller_name || log.intent_detected) && (
                      <span className="block truncate text-xs text-muted-foreground">
                        {log.caller_company || (log.caller_name ? formatPhone(log.caller_id) : callReasonLabel(log.intent_detected))}
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    <span className="inline-flex items-center gap-1.5">
                      <DispositionBadge value={log.disposition} />
                      {log.is_test && <TestBadge />}
                    </span>
                  </TableCell>
                  <TableCell className="text-right text-muted-foreground">
                    <DurationBar seconds={log.duration_seconds} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
    </section>
  );
}

/** "21:14" for today's calls; "21:14" over "23 Oct" for earlier ones, in the organisation's own day. */
function CallTime({ startedAt, zone, now }: { startedAt: string; zone: string; now: number }) {
  const at = parseUtc(startedAt);
  if (!at) return <>—</>;
  const day = dayLineIn(zone, at);
  return (
    <time dateTime={startedAt} className="grid">
      <span>{clockIn(zone, at).time}</span>
      {day !== dayLineIn(zone, now) && <span className="text-xs">{day.replace(/^\w+ /, "")}</span>}
    </time>
  );
}
