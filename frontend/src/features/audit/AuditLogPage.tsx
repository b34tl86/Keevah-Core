import { useQuery } from "@tanstack/react-query";
import { DownloadIcon, ScrollTextIcon, SearchXIcon } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { useUser } from "@/auth/auth";
import { ToneBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/PageHeader";
import { Pagination } from "@/components/common/Pagination";
import { PhoneListBar } from "@/components/common/PhoneFilters";
import { RemovableChips } from "@/components/common/RemovableChips";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useTenantNames } from "@/features/tenants/api";
import { FilterSelect, SearchInput, SkeletonRows } from "@/features/users/table-parts";
import { useIsMobile } from "@/hooks/use-mobile";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { formatDateTime, zoneLabel } from "@/lib/format";
import { isSuper } from "@/lib/roles";
import { AUDIT_PAGE_SIZE, auditExportUrl, auditQuery, type AuditCategory, type AuditOutcome } from "./api";
import { AuditRows } from "./AuditRows";
import { eventLabel, eventSummary, OUTCOMES } from "./describe";

type CategoryFilter = AuditCategory | "all";
type OutcomeFilter = AuditOutcome | "any";

const CATEGORY_OPTIONS: ReadonlyArray<{ value: CategoryFilter; label: string }> = [
  { value: "all", label: "All types" },
  { value: "signins", label: "Sign-ins" },
  { value: "calls", label: "Calls" },
  { value: "messages", label: "Messages and shares" },
  { value: "exports", label: "Exports" },
  { value: "users", label: "Users" },
  { value: "settings", label: "Settings" },
];
const OUTCOME_OPTIONS: ReadonlyArray<{ value: OutcomeFilter; label: string }> = [
  { value: "any", label: "Any result" },
  { value: "success", label: "Done" },
  { value: "failure", label: "Failed" },
  { value: "skipped", label: "Not sent" },
  { value: "denied", label: "Blocked" },
];

export function AuditLogPage() {
  const me = useUser();
  const superActor = isSuper(me.role);
  return (
    <AuditLog
      title="Audit log"
      description={
        superActor
          ? "Sign-ins and administrative changes across every organisation. Entries can't be edited or deleted."
          : `Sign-ins and administrative changes in ${me.tenant_name ?? "your organisation"}. Entries can't be edited or deleted.`
      }
    />
  );
}

function DateField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const phone = useIsMobile();
  return (
    <label className="flex items-center gap-2 text-sm text-muted-foreground">
      {label}
      <Input type="date" value={value} onChange={(e) => onChange(e.target.value)} className={phone ? "min-h-11 w-auto" : "w-auto"} />
    </label>
  );
}

/** The audit table with its filters. A person's Activity page is the same table with `person` fixed. */
export function AuditLog({
  title,
  description,
  back,
  person,
}: {
  title: string;
  description: ReactNode;
  back?: { to: string; label: string };
  person?: number;
}) {
  const me = useUser();
  const isMobile = useIsMobile();
  const superActor = isSuper(me.role);
  const tenantNames = useTenantNames();
  const [category, setCategory] = useState<CategoryFilter>("all");
  const [outcome, setOutcome] = useState<OutcomeFilter>("any");
  const [search, setSearch] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(1);
  const actor = useDebouncedValue(search.trim());
  // A link from a call (?call=123) filters to that call; the chip takes it off.
  const [params, setParams] = useSearchParams();
  const callParam = Number(params.get("call"));
  const call = Number.isInteger(callParam) && callParam > 0 ? callParam : undefined;

  const filters = {
    category: category === "all" ? undefined : category,
    outcome: outcome === "any" ? undefined : outcome,
    actor: actor || undefined,
    person,
    call,
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
  };
  const events = useQuery(auditQuery({ ...filters, page }));
  const filtered = category !== "all" || outcome !== "any" || actor !== "" || call !== undefined || dateFrom !== "" || dateTo !== "";
  const removeCall = () => {
    setParams((p) => {
      const next = new URLSearchParams(p);
      next.delete("call");
      return next;
    });
    setPage(1);
  };
  const callChip = call === undefined ? [] : [{ key: "call", label: `Call #${call}`, value: "" }];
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
    setDateFrom("");
    setDateTo("");
    if (call !== undefined) removeCall();
    setPage(1);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title={title}
        description={description}
        back={back}
        actions={
          <Button variant="outline" className={isMobile ? "min-h-11" : undefined} asChild>
            <a href={auditExportUrl(filters)} download>
              <DownloadIcon data-icon="inline-start" aria-hidden="true" />
              Export CSV
            </a>
          </Button>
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
                ...(outcome === "any" ? [] : [{ key: "outcome", label: "Result", value: OUTCOME_OPTIONS.find((o) => o.value === outcome)?.label ?? outcome }]),
                ...(dateFrom ? [{ key: "from", label: "From", value: dateFrom }] : []),
                ...(dateTo ? [{ key: "to", label: "To", value: dateTo }] : []),
                ...callChip,
              ]}
              onRemove={(key) => {
                if (key === "category") onFilter(setCategory)("all");
                else if (key === "outcome") onFilter(setOutcome)("any");
                else if (key === "from") onFilter(setDateFrom)("");
                else if (key === "to") onFilter(setDateTo)("");
                else removeCall();
              }}
              onClearAll={() => {
                setCategory("all");
                setOutcome("any");
                setDateFrom("");
                setDateTo("");
                if (call !== undefined) removeCall();
                setPage(1);
              }}
              title="Filter events"
              doneLabel="Show events"
            >
              <div className="grid gap-2">
                <FilterSelect label="Filter by type" value={category} onChange={onFilter(setCategory)} options={CATEGORY_OPTIONS} />
                <FilterSelect label="Filter by result" value={outcome} onChange={onFilter(setOutcome)} options={OUTCOME_OPTIONS} />
                <DateField label="From" value={dateFrom} onChange={onFilter(setDateFrom)} />
                <DateField label="To" value={dateTo} onChange={onFilter(setDateTo)} />
              </div>
            </PhoneListBar>
          </div>
        ) : (
          <div className="flex flex-col gap-2 border-b p-(--card-spacing) sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Search by email"
              placeholder="Search by email"
              value={search}
              onChange={onFilter(setSearch)}
              className="sm:max-w-xs"
            />
            <div className="grid grid-cols-2 gap-2 sm:flex">
              <FilterSelect label="Filter by type" value={category} onChange={onFilter(setCategory)} options={CATEGORY_OPTIONS} />
              <FilterSelect label="Filter by result" value={outcome} onChange={onFilter(setOutcome)} options={OUTCOME_OPTIONS} />
            </div>
            {/* Their own row when the bar is full, so a narrow window never squeezes them. */}
            <div className="flex flex-wrap gap-2 sm:basis-full">
              <DateField label="From" value={dateFrom} onChange={onFilter(setDateFrom)} />
              <DateField label="To" value={dateTo} onChange={onFilter(setDateTo)} />
            </div>
            {callChip.length > 0 && (
              <div className="sm:basis-full">
                <RemovableChips chips={callChip} onRemove={removeCall} onClearAll={removeCall} />
              </div>
            )}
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
              description="Try a different type, result, date or email."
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
              description="What people do in Keevah will appear here as it happens."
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
                <TableHead scope="col">Result</TableHead>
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
