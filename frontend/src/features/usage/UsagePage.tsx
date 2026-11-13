// Settings → Organisation → Usage: an organisation's calls and call minutes, month by month, from the month the
// organisation joined (or its first calls), at most 12 months.
// Admins see their own; a super admin picks one with ?tenant_id=. Never a cost: what the AI costs is the operator's
// business, on AI cost. Viewers never reach this page (router + API).
import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, useSearchParams } from "react-router";
import { useUser } from "@/auth/auth";
import { InfoTip } from "@/components/common/InfoTip";
import { PageHeader, useDocumentTitle } from "@/components/common/PageHeader";
import { ErrorState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { tenantQuery, tenantsQuery } from "@/features/tenants/api";
import { isStatus } from "@/lib/errors";
import { parseTenantId } from "@/lib/params";
import { isSuper as isSuperRole } from "@/lib/roles";
import { possessive } from "@/lib/wording";
import type { UsageMonth } from "@/types/api";
import { organisationUsageQuery } from "./api";
import { formatCount, formatMonth } from "./format";
import { PAGE_COLUMN } from "@/components/common/layout";

const PAGE_TITLE = "Usage";
const TABLE_HEADING_ID = "usage-by-month";

const calls = (n: number) => `${formatCount(n)} ${n === 1 ? "call" : "calls"}`;
const minutes = (n: number) => `${formatCount(n)} ${n === 1 ? "minute" : "minutes"}`;

export function UsagePage() {
  const user = useUser();
  const [params] = useSearchParams();
  const isSuper = isSuperRole(user.role);
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : user.tenant_id;
  // A super admin who hasn't chosen yet starts on the first organisation, as Reception settings does.
  const choosing = isSuper && tenantId === null && !params.has("tenant_id");
  const tenants = useQuery({ ...tenantsQuery(), enabled: choosing });
  const usage = useQuery({ ...organisationUsageQuery(isSuper ? tenantId : null), enabled: tenantId !== null });
  // The organisation's name, for the page's sentences (an admin's is on their account already).
  const tenant = useQuery({ ...tenantQuery(tenantId ?? 0), enabled: isSuper && tenantId !== null, staleTime: 60_000 });
  useDocumentTitle(PAGE_TITLE);

  if (isSuper && tenantId === null) {
    if (!choosing) return <Navigate to="/settings/organisations" replace />;
    if (tenants.data) {
      const first = tenants.data[0];
      return <Navigate to={first ? `/settings/usage?tenant_id=${first.id}` : "/settings/organisations"} replace />;
    }
    if (tenants.isError) {
      return <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />;
    }
  }
  if (!isSuper && tenantId === null) {
    return (
      <ErrorState
        title="Organisation not found"
        error={new Error("Your account isn't linked to an organisation.")}
        className="min-h-[50vh]"
      />
    );
  }

  const organisation = (isSuper ? tenant.data?.name : user.tenant_name) ?? "the organisation";
  const months = usage.data?.months;

  return (
    <div className={`${PAGE_COLUMN} space-y-6`}>
      <PageHeader
        title={PAGE_TITLE}
        description={`Calls the receptionist answered and their minutes, month by month; months follow ${possessive(organisation)} time zone.`}
        info={
          <>
            <p>Each call counts in whole minutes, rounded up. Test calls aren&apos;t counted.</p>
            {isSuper && (
              <p className="mt-2">
                The AI cost of every organisation's calls is on <Link to="/settings/platform-usage">AI cost</Link>.
              </p>
            )}
          </>
        }
      />
      {usage.isError && !months ? (
        <ErrorState
          error={usage.error}
          title={isStatus(usage.error, 404) ? "Organisation not found" : "Couldn't load the usage"}
          onRetry={isStatus(usage.error, 404) ? undefined : () => void usage.refetch()}
        />
      ) : !months ? (
        <div className="space-y-3" aria-busy="true">
          <span className="sr-only" role="status">
            Loading the usage…
          </span>
          <Skeleton className="h-5 w-72 max-w-full" aria-hidden="true" />
          <Skeleton className="h-96 w-full" aria-hidden="true" />
        </div>
      ) : (
        <MonthsTable months={months} />
      )}
    </div>
  );
}

function MonthsTable({ months }: { months: UsageMonth[] }) {
  const [now] = months;
  // Calls turned away by a blocklist (issue #35): shown apart, never in calls or minutes; only once there are some.
  const anyBlocked = months.some((m) => (m.blocked ?? 0) > 0);
  return (
    <section aria-labelledby={TABLE_HEADING_ID} className="space-y-3">
      <div className="space-y-1">
        <h2 id={TABLE_HEADING_ID} className="text-xl font-semibold tracking-[-0.01em]">
          Calls and minutes by month
        </h2>
        {now && (
          <p className="text-sm text-muted-foreground tabular-nums">
            This month so far: {calls(now.calls)} and {minutes(now.minutes)}.
          </p>
        )}
      </div>
      <div className="overflow-hidden rounded-md border bg-card">
        <Table aria-labelledby={TABLE_HEADING_ID}>
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Month</TableHead>
              <TableHead scope="col" className="text-right">
                Calls
              </TableHead>
              <TableHead scope="col" className="text-right">
                Minutes
              </TableHead>
              {anyBlocked && (
                <TableHead scope="col" className="text-right">
                  <span className="inline-flex items-center gap-1">
                    Blocked calls
                    <InfoTip label="Blocked calls">Blocked calls never reach the receptionist and don&apos;t count.</InfoTip>
                  </span>
                </TableHead>
              )}
            </TableRow>
          </TableHeader>
          <TableBody>
            {months.map((m, i) => (
              <TableRow key={m.month}>
                <th scope="row" className="px-3 py-3 text-left font-medium whitespace-nowrap">
                  {formatMonth(m.month)}
                  {i === 0 && (
                    <>
                      {" "}
                      <span className="ml-1 text-xs font-normal text-muted-foreground">so far</span>
                    </>
                  )}
                </th>
                <TableCell className="text-right">{formatCount(m.calls)}</TableCell>
                <TableCell className="text-right">{formatCount(m.minutes)}</TableCell>
                {anyBlocked && <TableCell className="text-right">{formatCount(m.blocked ?? 0)}</TableCell>}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}
