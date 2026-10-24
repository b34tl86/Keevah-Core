import { useQuery } from "@tanstack/react-query";
import { ArrowRightIcon, Building2Icon, PlusIcon } from "lucide-react";
import { Link } from "react-router";
import { cn } from "cn";
import { PageHeader } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { systemStatusQuery, type HealthCheck } from "@/features/system/api";
import { useNow } from "@/hooks/use-now";
import { pluralize } from "@/lib/format";
import { boardQuery, type BoardRow } from "./api";
import { DayStrip } from "./DayStrip";
import { IdentityPlate, LastCall, LocalClock, StatusWord } from "./parts";
import { RollingValue } from "./RollingValue";

/** The operator's first screen: every organisation on one board, and what needs attention. */
export function BoardPage() {
  const board = useQuery(boardQuery());
  const status = useQuery({ ...systemStatusQuery(), refetchInterval: 60_000 });
  const now = useNow();
  const rows = board.data?.organisations ?? [];
  const callsToday = rows.reduce((sum, r) => sum + r.calls_today, 0);

  return (
    <div className="space-y-6">
      <PageHeader
        title="All organisations"
        description={
          board.data
            ? `${pluralize(rows.length, "organisation")} · ${pluralize(callsToday, "call")} today, each counted from its own midnight.`
            : "Every client you run Keevah for, on one board."
        }
        actions={
          <Button variant="outline" asChild>
            <Link to="/settings/organisations">
              <PlusIcon data-icon="inline-start" aria-hidden="true" />
              New organisation
            </Link>
          </Button>
        }
      />
      <PlatformStrip checks={status.data?.checks} />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <section aria-labelledby="board-title" className="min-w-0">
          <h2 id="board-title" className="sr-only">
            Organisations
          </h2>
          {board.isError ? (
            <ErrorState error={board.error} onRetry={() => void board.refetch()} />
          ) : board.isPending ? (
            <div className="space-y-2" aria-hidden="true">
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-16 w-full" />
              ))}
            </div>
          ) : rows.length === 0 ? (
            <EmptyState
              icon={Building2Icon}
              title="No organisations yet"
              description={
                <>
                  Add the first client to start answering its calls.{" "}
                  <Link to="/settings/organisations">Add an organisation</Link>.
                </>
              }
            />
          ) : (
            <>
            {/* Phones: each row stacks, so nothing scrolls sideways. */}
            <ul aria-label="Organisations" className="divide-y divide-board-rule rounded-md border bg-card md:hidden">
              {rows.map((row) => (
                <li key={row.id} className="relative space-y-3 p-4">
                  <div className="flex items-start justify-between gap-3">
                    <IdentityPlate row={row} link={`/organisations/${row.id}`} />
                    <LocalClock zone={row.time_zone} now={now} className="shrink-0" />
                  </div>
                  <StatusWord row={row} now={now} inline />
                  <DayStrip hours={row.hours_today} hoursSet={row.hours_set} callTimes={row.call_times_today} zone={row.time_zone} now={now} />
                  <p className="flex justify-between text-sm text-muted-foreground">
                    <span>
                      <span className="text-base font-semibold text-foreground tabular-nums">{row.calls_today}</span> calls today
                    </span>
                    <span>
                      Last call <LastCall row={row} />
                    </span>
                  </p>
                </li>
              ))}
            </ul>
            <div className="hidden overflow-hidden rounded-md border bg-card md:block">
              <Table aria-label="Organisations">
                <TableHeader>
                  <TableRow>
                    <TableHead scope="col">Organisation</TableHead>
                    <TableHead scope="col">Local time</TableHead>
                    <TableHead scope="col" className="min-w-52">
                      Status
                    </TableHead>
                    <TableHead scope="col" className="w-[26%] min-w-36">
                      Today, 00–24
                    </TableHead>
                    <TableHead scope="col" className="text-right">
                      Calls today
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((row) => (
                    <BoardTableRow key={row.id} row={row} now={now} />
                  ))}
                </TableBody>
              </Table>
            </div>
            </>
          )}
        </section>
        <NeedsAttention rows={rows} checks={status.data?.checks} loading={board.isPending} />
      </div>
    </div>
  );
}

function BoardTableRow({ row, now }: { row: BoardRow; now: number }) {
  return (
    <TableRow className={cn("relative", !row.is_active && "text-muted-foreground")}>
      <TableCell className="py-3.5">
        <IdentityPlate row={row} link={`/organisations/${row.id}`} />
      </TableCell>
      <TableCell>
        <LocalClock zone={row.time_zone} now={now} />
      </TableCell>
      <TableCell>
        <StatusWord row={row} now={now} />
      </TableCell>
      <TableCell>
        <DayStrip
          hours={row.hours_today}
          hoursSet={row.hours_set}
          callTimes={row.call_times_today}
          zone={row.time_zone}
          now={now}
        />
      </TableCell>
      <TableCell className="text-right">
        <span className="block text-xl font-semibold tabular-nums">
          {row.live_calls > 0 && (
            <span className="mr-2 align-middle text-xs font-medium text-tone-success-fg">
              <RollingValue value={`${row.live_calls} live`} />
            </span>
          )}
          <RollingValue value={String(row.calls_today)} />
        </span>
        <span className="block text-xs text-muted-foreground">
          last <LastCall row={row} />
        </span>
      </TableCell>
    </TableRow>
  );
}

const PLATFORM_CHECKS = ["telephony", "ai_problems", "email", "live_calls"];
const DOT: Record<string, string> = {
  ok: "bg-tone-success-fg",
  warning: "bg-tone-warning-fg",
  error: "bg-tone-danger-fg",
  not_configured: "bg-muted-foreground",
};

/** The platform under every organisation: telephony, the AI, email, calls in progress. */
function PlatformStrip({ checks }: { checks?: HealthCheck[] }) {
  const shown = (checks ?? []).filter((c) => PLATFORM_CHECKS.includes(c.name));
  return (
    <section aria-label="Platform" className="flex flex-wrap items-center gap-x-6 gap-y-2 border-y py-2.5 text-sm">
      {checks === undefined ? (
        <Skeleton className="h-5 w-96" aria-hidden="true" />
      ) : (
        shown.map((c) => (
          <span key={c.name} className="inline-flex items-center gap-2" title={c.detail}>
            <span aria-hidden="true" className={cn("size-2 rounded-full", DOT[c.status])} />
            <span className="font-medium">{c.label}</span>
            <span className="hidden text-muted-foreground lg:inline">{c.detail}</span>
          </span>
        ))
      )}
      <Link to="/system" className="ml-auto inline-flex items-center gap-1 text-sm font-medium">
        System health
        <ArrowRightIcon className="size-3.5" aria-hidden="true" />
      </Link>
    </section>
  );
}

interface Issue {
  key: string;
  severity: "danger" | "warning";
  title: string;
  detail: string;
  to: string;
  action: string;
}

function issuesFrom(rows: BoardRow[], checks: HealthCheck[] = []): Issue[] {
  const issues: Issue[] = [];
  for (const c of checks) {
    if (c.status === "error" || (c.status === "warning" && !["ai_problems", "email"].includes(c.name))) {
      issues.push({ key: `check-${c.name}`, severity: c.status === "error" ? "danger" : "warning", title: c.label,
                    detail: c.detail, to: "/system", action: "Open System health" });
    }
  }
  for (const r of rows) {
    if (r.failed_emails_24h) {
      issues.push({
        key: `email-${r.id}`, severity: "danger", title: r.name,
        detail: `${pluralize(r.failed_emails_24h, "call summary", "call summaries")} couldn't be emailed in the last 24 hours`,
        to: `/settings/reception?tenant_id=${r.id}#notifications`, action: "Check email notifications",
      });
    }
    if (r.ai_problems_24h) {
      issues.push({
        key: `ai-${r.id}`, severity: "warning", title: r.name,
        detail: `${pluralize(r.ai_problems_24h, "call")} couldn't reach the AI or lost it in the last 24 hours`,
        to: `/call-logs?tenant_id=${r.id}`, action: "See its calls",
      });
    }
  }
  return issues.sort((a, b) => (a.severity === b.severity ? 0 : a.severity === "danger" ? -1 : 1));
}

function NeedsAttention({ rows, checks, loading }: { rows: BoardRow[]; checks?: HealthCheck[]; loading: boolean }) {
  const issues = issuesFrom(rows, checks);
  return (
    <section aria-labelledby="attention-title" className="space-y-3">
      <h2 id="attention-title" className="text-xl font-semibold tracking-[-0.01em]">
        Needs attention
      </h2>
      {loading ? (
        <Skeleton className="h-24 w-full" aria-hidden="true" />
      ) : issues.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing right now. Every organisation is running normally.</p>
      ) : (
        <ul className="divide-y divide-board-rule rounded-md border bg-card">
          {issues.map((issue) => (
            <li key={issue.key} className="flex gap-3 px-4 py-3">
              <span
                aria-hidden="true"
                className={cn(
                  "mt-1.5 size-2.5 shrink-0 rounded-full",
                  issue.severity === "danger" ? "bg-tone-danger-fg" : "bg-tone-warning-fg",
                )}
              />
              <div className="min-w-0 space-y-1">
                <p className="font-semibold">
                  <span className="sr-only">{issue.severity === "danger" ? "Failing: " : "Warning: "}</span>
                  {issue.title}
                </p>
                <p className="text-sm text-muted-foreground">{issue.detail}</p>
                <Link to={issue.to} className="inline-flex items-center gap-1 text-sm font-medium">
                  {issue.action}
                  <ArrowRightIcon className="size-3.5" aria-hidden="true" />
                </Link>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
