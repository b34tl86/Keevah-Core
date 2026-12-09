import { useQuery } from "@tanstack/react-query";
import { ScrollTextIcon, SearchXIcon } from "lucide-react";
import { useState } from "react";
import { useUser } from "@/auth/auth";
import { ToneBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/PageHeader";
import { Pagination } from "@/components/common/Pagination";
import { PhoneListBar } from "@/components/common/PhoneFilters";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useTenantNames } from "@/features/tenants/api";
import { FilterSelect, SearchInput, SkeletonRows } from "@/features/users/table-parts";
import { useIsMobile } from "@/hooks/use-mobile";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { formatDateTime, zoneLabel } from "@/lib/format";
import { isSuper } from "@/lib/roles";
import { AUDIT_PAGE_SIZE, auditQuery, type AuditCategory, type AuditOutcome } from "./api";
import { AuditRows } from "./AuditRows";
import { eventLabel, eventSummary, OUTCOMES } from "./describe";

type CategoryFilter = AuditCategory | "all";
type OutcomeFilter = AuditOutcome | "any";

const CATEGORY_OPTIONS: ReadonlyArray<{ value: CategoryFilter; label: string }> = [
  { value: "all", label: "All events" },
  { value: "auth", label: "Sign-ins & passwords" },
  { value: "user", label: "User changes" },
  { value: "call_logs", label: "Exports" },
  { value: "reports", label: "Reports" },
  { value: "settings", label: "Settings" },
  { value: "tenant", label: "Organisations" },
];
const OUTCOME_OPTIONS: ReadonlyArray<{ value: OutcomeFilter; label: string }> = [
  { value: "any", label: "Any outcome" },
  { value: "success", label: "Succeeded" },
  { value: "failure", label: "Failed" },
  { value: "denied", label: "Blocked" },
];

export function AuditLogPage() {
  const me = useUser();
  const isMobile = useIsMobile();
  const superActor = isSuper(me.role);
  const tenantNames = useTenantNames();
  const [category, setCategory] = useState<CategoryFilter>("all");
  const [outcome, setOutcome] = useState<OutcomeFilter>("any");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const actor = useDebouncedValue(search.trim());

  const events = useQuery(
    auditQuery({
      category: category === "all" ? undefined : category,
      outcome: outcome === "any" ? undefined : outcome,
      actor: actor || undefined,
      page,
    }),
  );
  const filtered = category !== "all" || outcome !== "any" || actor !== "";
  const onFilter =
    <T,>(set: (v: T) => void) =>
    (value: T) => {
      set(value);
      setPage(1);
    };
  const clearFilters = () => {
    setCategory("all");
    setOutcome("any");
    setSearch("");
    setPage(1);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Audit log"
        description={
          superActor
            ? "Sign-ins and administrative changes across every organisation. Entries can't be edited or deleted."
            : `Sign-ins and administrative changes in ${me.tenant_name ?? "your organisation"}. Entries can't be edited or deleted.`
        }
      />

      <Card className="gap-0 py-0">
        {isMobile ? (
          <div className="border-b p-(--card-spacing)">
            <PhoneListBar
              search={
                <div className="min-w-0 flex-1">
                  <SearchInput label="Search by email" placeholder="Search by email" value={search} onChange={onFilter(setSearch)} />
                </div>
              }
              chips={[
                ...(category === "all" ? [] : [{ key: "category", label: "Type", value: CATEGORY_OPTIONS.find((o) => o.value === category)?.label ?? category }]),
                ...(outcome === "any" ? [] : [{ key: "outcome", label: "Outcome", value: OUTCOME_OPTIONS.find((o) => o.value === outcome)?.label ?? outcome }]),
              ]}
              onRemove={(key) => (key === "category" ? onFilter(setCategory)("all") : onFilter(setOutcome)("any"))}
              onClearAll={() => {
                setCategory("all");
                setOutcome("any");
                setPage(1);
              }}
              title="Filter events"
              doneLabel="Show events"
            >
              <div className="grid gap-2">
                <FilterSelect label="Filter by type" value={category} onChange={onFilter(setCategory)} options={CATEGORY_OPTIONS} />
                <FilterSelect label="Filter by outcome" value={outcome} onChange={onFilter(setOutcome)} options={OUTCOME_OPTIONS} />
              </div>
            </PhoneListBar>
          </div>
        ) : (
          <div className="flex flex-col gap-2 border-b p-(--card-spacing) sm:flex-row sm:items-center">
            <SearchInput
              label="Search by email"
              placeholder="Search by email"
              value={search}
              onChange={onFilter(setSearch)}
              className="sm:max-w-xs"
            />
            <div className="grid grid-cols-2 gap-2 sm:flex">
              <FilterSelect label="Filter by type" value={category} onChange={onFilter(setCategory)} options={CATEGORY_OPTIONS} />
              <FilterSelect label="Filter by outcome" value={outcome} onChange={onFilter(setOutcome)} options={OUTCOME_OPTIONS} />
            </div>
          </div>
  
        )}

        {events.isError ? (
          <ErrorState error={events.error} title="Couldn't load the audit log" onRetry={() => void events.refetch()} />
        ) : events.isPending ? (
          <>
            <p role="status" className="sr-only">
              Loading the audit log…
            </p>
            <SkeletonRows />
          </>
        ) : events.data.items.length === 0 ? (
          filtered ? (
            <EmptyState
              icon={SearchXIcon}
              title="No events match"
              description="Try a different type, outcome or email."
              action={
                <Button variant="outline" onClick={clearFilters}>
                  Clear filters
                </Button>
              }
            />
          ) : (
            <EmptyState
              icon={ScrollTextIcon}
              title="Nothing recorded yet"
              description="Sign-ins, user changes and exports will appear here as they happen."
            />
          )
        ) : isMobile ? (
          <AuditRows items={events.data.items} superActor={superActor} tenantNames={tenantNames} />
        ) : (
          <Table aria-label="Audit log" aria-busy={events.isPlaceholderData}>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead scope="col" className="pl-(--card-spacing)">
                  When ({zoneLabel()})
                </TableHead>
                <TableHead scope="col">Event</TableHead>
                <TableHead scope="col">Who</TableHead>
                {superActor && (
                  <TableHead scope="col" className="hidden lg:table-cell">
                    Organisation
                  </TableHead>
                )}
                <TableHead scope="col">Outcome</TableHead>
                <TableHead scope="col" className="hidden pr-(--card-spacing) md:table-cell">
                  From
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {events.data.items.map((event) => {
                const summary = eventSummary(event);
                const who = event.actor_email ?? event.subject ?? "System";
                const outcomeInfo = OUTCOMES[event.outcome] ?? { label: event.outcome, tone: "neutral" as const };
                return (
                  <TableRow key={event.id}>
                    <TableCell className="pl-(--card-spacing) whitespace-nowrap text-muted-foreground tabular-nums">
                      {formatDateTime(event.created_at)}
                    </TableCell>
                    <TableCell className="max-w-md">
                      <div className="font-medium">{eventLabel(event.action)}</div>
                      {summary && <div className="truncate text-xs text-muted-foreground" title={summary}>{summary}</div>}
                    </TableCell>
                    <TableCell className="max-w-56 truncate" title={who}>
                      {who}
                    </TableCell>
                    {superActor && (
                      <TableCell className="hidden text-muted-foreground lg:table-cell">
                        {event.tenant_id === null ? "Platform" : (tenantNames.get(event.tenant_id) ?? `#${event.tenant_id}`)}
                      </TableCell>
                    )}
                    <TableCell>
                      <ToneBadge tone={outcomeInfo.tone}>{outcomeInfo.label}</ToneBadge>
                    </TableCell>
                    <TableCell className="hidden pr-(--card-spacing) font-mono text-xs text-muted-foreground md:table-cell">
                      {event.ip ?? "—"}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
        {events.isSuccess && events.data.total > 0 && (
          <div className="border-t p-(--card-spacing)">
            <Pagination
              page={page}
              pageSize={AUDIT_PAGE_SIZE}
              total={events.data.total}
              onPageChange={setPage}
              busy={events.isFetching}
            />
          </div>
        )}
      </Card>
    </div>
  );
}
