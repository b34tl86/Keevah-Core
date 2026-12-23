import { useQuery } from "@tanstack/react-query";
import {
  BanIcon,
  CheckCircle2Icon,
  DownloadIcon,
  FlaskConicalIcon,
  GlobeIcon,
  InfoIcon,
  LanguagesIcon,
  MoonIcon,
  OctagonAlertIcon,
  PhoneForwardedIcon,
  PhoneIcon,
  PhoneMissedIcon,
  PhoneOffIcon,
  SearchIcon,
  SearchXIcon,
  ShieldAlertIcon,
  SlidersHorizontalIcon,
  TriangleAlertIcon,
  UsersIcon,
  VoicemailIcon,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ComponentType } from "react";
import { Link, Outlet, useParams } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { DurationBar } from "@/components/common/DurationBar";
import { boardQuery, type BoardRow } from "@/features/board/api";
import { OrgPlate } from "@/features/board/parts";
import { BlockCallerButton } from "@/features/call-blocking/BlockCallerButton";
import { PageHeader } from "@/components/common/PageHeader";
import { Pagination } from "@/components/common/Pagination";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useTenantNames } from "@/features/tenants/api";
import { useCallLogZone } from "./useCallLogZone";
import { callReasonLabel } from "@/lib/callReasons";
import { formatDateTime, formatDuration, pluralize, zoneLabel } from "@/lib/format";
import { formatPhone } from "@/lib/phone";
import { can, departmentsOf } from "@/lib/capabilities";
import { DISPOSITIONS, SPAM_REASONS, TONE_CLASSES, type Tone } from "@/lib/status";
import type { CallLog, Disposition } from "@/types/api";
import { CALL_LOGS_PAGE_SIZE, callLogsQuery, exportUrl } from "./api";
import { departmentsLine } from "./copy";
import { useIsMobile } from "@/hooks/use-mobile";
import { CallLogRows, CallLogRowsSkeleton } from "./CallLogRows";
import { DebouncedInput, FilterBar } from "./FilterBar";
import { FilterSheet } from "./FilterSheet";
import { FilterChips } from "./FilterChips";
import { spokenBadge } from "./language";
import { lastTransferOutcome } from "./transfers";
import { TEXT_FILTER_MAX, useCallLogFilters } from "./useCallLogFilters";

/** Handed to the :callId child route (the detail sheet) through <Outlet context>. */
export interface CallLogsOutletContext {
  /** Put focus back on the row that opened the sheet, if it's on screen. */
  returnFocus: (callId: string) => void;
}

const RESULTS_HEADING_ID = "call-results-heading";
const SKELETON_ROWS = 8;
// Low-priority columns drop out on narrow screens; the table also scrolls sideways.
const COL = {
  first: "pl-(--card-spacing)",
  org: "hidden md:table-cell",
  lgOnly: "hidden lg:table-cell",
  last: "pr-(--card-spacing) text-right",
};

export function CallLogsPage() {
  const user = useUser();
  const { callId } = useParams();
  const { filters, page, search, setFilters, setPage, clearAll, activeCount, canFilterTenant } = useCallLogFilters();
  const tenantNames = useTenantNames();
  const zone = useCallLogZone(filters.tenant_id);
  const list = useQuery(callLogsQuery(filters, page));
  const resultsRef = useRef<HTMLElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const showOrg = user.is_super_admin;
  const departments = departmentsOf(user);
  const hasFilters = activeCount > 0;
  const phone = useIsMobile();
  const [filterOpen, setFilterOpen] = useState(false);
  const canMark = can(user, "calls.mark_returned");
  // The search box has its own place on a phone, so the Filter button counts the rest.
  const sheetCount = activeCount - (filters.q !== undefined ? 1 : 0);
  const settled = list.data && !list.isPlaceholderData ? list.data : undefined;

  // A ?page= past the end (an old bookmark, or calls removed since): go to the last real page.
  const lastPage = settled ? Math.max(1, Math.ceil(settled.total / CALL_LOGS_PAGE_SIZE)) : null;
  const outOfRange = lastPage !== null && page > lastPage;
  useEffect(() => {
    if (outOfRange && lastPage !== null) setPage(lastPage, { replace: true });
  }, [outOfRange, lastPage, setPage]);

  const focusResults = useCallback(() => headingRef.current?.focus(), []);
  const goToPage = (next: number) => {
    setPage(next);
    resultsRef.current?.scrollIntoView({ block: "start" });
  };
  const clearFilters = () => {
    clearAll();
    focusResults(); // the button that was clicked is about to disappear
  };

  const outletContext = useMemo<CallLogsOutletContext>(
    () => ({
      returnFocus: (id) => {
        const links = resultsRef.current?.querySelectorAll<HTMLAnchorElement>("a[data-call-id]") ?? [];
        Array.from(links)
          .find((a) => a.dataset.callId === id)
          ?.focus();
      },
    }),
    [],
  );

  // Empty while a new page or filter loads, so the same count is announced again once it settles.
  let announcement = "";
  if (list.isPending) announcement = "Loading calls…";
  else if (settled) announcement = settled.total ? `${pluralize(settled.total, "call")} found` : "No calls found";

  let body;
  if (list.isPending || outOfRange) {
    body = phone ? <CallLogRowsSkeleton /> : <CallLogTable showOrg={showOrg} />;
  } else if (list.isError) {
    body = <ErrorState error={list.error} title="Couldn't load calls" onRetry={() => void list.refetch()} />;
  } else if (list.data.items.length === 0) {
    body = hasFilters ? (
      <EmptyState
        icon={SearchXIcon}
        title="No calls match these filters"
        description="Try a broader search or a wider date range."
        action={
          <Button variant="outline" onClick={clearFilters}>
            Clear filters
          </Button>
        }
      />
    ) : (
      <EmptyState
        icon={PhoneOffIcon}
        title="No calls yet"
        description="Once the PBX routes calls to the AI receptionist they'll be listed here."
      />
    );
  } else if (phone) {
    body = (
      <CallLogRows
        rows={list.data.items}
        zone={zone}
        activeId={callId}
        linkSearch={search}
        canMark={canMark}
        busy={list.isPlaceholderData}
      />
    );
  } else {
    body = (
      <CallLogTable
        rows={list.data.items}
        showOrg={showOrg}
        tenantNames={tenantNames}
        zone={zone}
        activeId={callId}
        linkSearch={search}
        busy={list.isPlaceholderData}
      />
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Call logs"
        description={`Every call the receptionist handled — search, filter and open a call to read its transcript. Times are in ${zoneLabel(new Date(), zone)}.`}
        actions={
          can(user, "calls.export") ? (
            <Button variant="outline" className={phone ? "min-h-11" : undefined} asChild>
              <a href={exportUrl(filters)} download>
                <DownloadIcon data-icon="inline-start" aria-hidden="true" />
                Export CSV
              </a>
            </Button>
          ) : undefined
        }
      />

      {departments && <p className="text-sm text-muted-foreground">{departmentsLine(departments)}</p>}

      <div className="space-y-3">
        {phone ? (
          <form role="search" aria-label="Search calls" className="flex items-center gap-2" onSubmit={(e) => e.preventDefault()}>
            <div className="relative min-w-0 flex-1">
              <SearchIcon
                aria-hidden="true"
                className="pointer-events-none absolute top-1/2 start-3 size-4 -translate-y-1/2 text-muted-foreground"
              />
              <DebouncedInput
                type="search"
                aria-label="Search calls"
                className="h-11 ps-9 text-base"
                placeholder="Caller, company, reference or intent"
                maxLength={TEXT_FILTER_MAX.q}
                autoComplete="off"
                value={filters.q ?? ""}
                onCommit={(q) => setFilters({ q }, { replace: true })}
              />
            </div>
            <Button type="button" variant="outline" className="min-h-11 shrink-0" onClick={() => setFilterOpen(true)}>
              <SlidersHorizontalIcon data-icon="inline-start" aria-hidden="true" />
              {sheetCount > 0 ? `Filter (${sheetCount})` : "Filter"}
            </Button>
            <FilterSheet
              open={filterOpen}
              onOpenChange={setFilterOpen}
              filters={filters}
              canFilterTenant={canFilterTenant}
              onChange={setFilters}
            />
          </form>
        ) : (
          <FilterBar filters={filters} canFilterTenant={canFilterTenant} onChange={setFilters} />
        )}
        <FilterChips
          filters={filters}
          tenantNames={tenantNames}
          onRemove={(key) => setFilters({ [key]: undefined })}
          onClearAll={clearAll}
          onEmptied={focusResults}
        />
      </div>

      <section ref={resultsRef} aria-labelledby={RESULTS_HEADING_ID} className="scroll-mt-20">
        <Card className="gap-0">
          <CardHeader className="border-b">
            <CardTitle>
              <h2 id={RESULTS_HEADING_ID} ref={headingRef} tabIndex={-1}>
                {list.data ? pluralize(list.data.total, "call") : "Calls"}
              </h2>
            </CardTitle>
            <CardDescription>{hasFilters ? "Matching your filters, newest first." : "Newest first."}</CardDescription>
            <CardAction className="self-center">
              {list.isFetching && !list.isPending && (
                <Spinner className="text-muted-foreground" aria-label="Updating results" />
              )}
            </CardAction>
          </CardHeader>
          {/* Announces the outcome of a search or filter change (WCAG 4.1.3). */}
          <p role="status" className="sr-only">
            {announcement}
          </p>
          <CardContent className="px-0">{body}</CardContent>
          {/* Stays put (with the previous total) while the next page loads, so focus isn't lost. */}
          {list.data && list.data.total > 0 && !list.isError && !outOfRange && (
            <div className="border-t px-(--card-spacing) pt-(--card-spacing)">
              <Pagination page={page} pageSize={CALL_LOGS_PAGE_SIZE} total={list.data.total} onPageChange={goToPage} />
            </div>
          )}
        </Card>
      </section>

      <Outlet context={outletContext} />
    </div>
  );
}

function CallLogTable({
  rows,
  showOrg,
  tenantNames,
  zone,
  activeId,
  linkSearch = "",
  busy = false,
}: {
  /** Omitted while the first page loads: renders skeleton rows. */
  rows?: CallLog[];
  showOrg: boolean;
  tenantNames?: Map<number, string>;
  /** The zone to show times in; omitted: the signed-in user's own. */
  zone?: string;
  activeId?: string;
  linkSearch?: string;
  busy?: boolean;
}) {
  const board = useQuery({ ...boardQuery(), enabled: showOrg });
  const organisations = new Map((board.data?.organisations ?? []).map((r) => [r.id, r]));
  const loading = rows === undefined;
  return (
    <Table
      aria-labelledby={RESULTS_HEADING_ID}
      aria-busy={loading || busy || undefined}
      className={cn("transition-opacity", busy && "opacity-60")}
    >
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead scope="col" className={COL.first} aria-sort="descending">
            Started
          </TableHead>
          <TableHead scope="col">Caller</TableHead>
          {showOrg && (
            <TableHead scope="col" className={COL.org}>
              Organisation
            </TableHead>
          )}
          <TableHead scope="col" className={COL.lgOnly}>
            Reference
          </TableHead>
          <TableHead scope="col" className={COL.lgOnly}>
            Intent
          </TableHead>
          <TableHead scope="col">Outcome</TableHead>
          <TableHead scope="col">Transferred to</TableHead>
          <TableHead scope="col" className={COL.last}>
            Duration
          </TableHead>
        </TableRow>
      </TableHeader>
      {loading ? (
        <TableBody aria-hidden="true">
          {Array.from({ length: SKELETON_ROWS }, (_, i) => (
            <TableRow key={i} className="hover:bg-transparent">
              <TableCell className={COL.first}>
                <Skeleton className="h-4 w-32" />
              </TableCell>
              <TableCell>
                <Skeleton className="h-4 w-28" />
                <Skeleton className="mt-1.5 h-3 w-40" />
              </TableCell>
              {showOrg && (
                <TableCell className={COL.org}>
                  <Skeleton className="h-4 w-24" />
                </TableCell>
              )}
              <TableCell className={COL.lgOnly}>
                <Skeleton className="h-4 w-16" />
              </TableCell>
              <TableCell className={COL.lgOnly}>
                <Skeleton className="h-4 w-24" />
              </TableCell>
              <TableCell>
                <Skeleton className="h-5 w-20 rounded-full" />
              </TableCell>
              <TableCell>
                <Skeleton className="h-4 w-10" />
              </TableCell>
              <TableCell className={COL.last}>
                <Skeleton className="ml-auto h-4 w-12" />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      ) : (
        <TableBody>
          {rows.map((log) => (
            <CallLogRow
              key={log.id}
              log={log}
              showOrg={showOrg}
              org={organisations.get(log.tenant_id)}
              orgName={tenantNames?.get(log.tenant_id)}
              zone={zone}
              active={activeId === String(log.id)}
              linkSearch={linkSearch}
            />
          ))}
        </TableBody>
      )}
    </Table>
  );
}

const DISPOSITION_ICONS: Record<Disposition, ComponentType<{ className?: string; "aria-hidden"?: boolean }>> = {
  completed: CheckCircle2Icon,
  transferred: PhoneForwardedIcon,
  voicemail: VoicemailIcon,
  abandoned: PhoneMissedIcon,
  blocked: BanIcon,
};

function HoverTip({ tip, align = "center", children }: { tip: string; align?: "center" | "end"; children: React.ReactNode }) {
  return (
    <span
      data-tip={tip}
      className={cn(
        "relative z-10 inline-flex after:pointer-events-none after:absolute after:bottom-full after:z-50 after:mb-1.5 after:w-max after:max-w-64 after:rounded-md after:bg-foreground after:px-2.5 after:py-1 after:text-xs after:font-normal after:whitespace-normal after:text-background after:opacity-0 after:shadow-md after:transition-opacity after:content-[attr(data-tip)] hover:after:opacity-100 focus-within:after:opacity-100",
        align === "end" ? "after:right-0" : "after:left-1/2 after:-translate-x-1/2",
      )}
    >
      {children}
    </span>
  );
}

function OutcomeIcon({
  icon: Icon,
  tone,
  label,
  hint,
}: {
  icon: ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
  tone: Tone;
  label: string;
  hint?: string;
}) {
  return (
    <HoverTip tip={hint ?? label}>
      <span
        tabIndex={0}
        className={cn(
          "inline-flex size-6 shrink-0 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring",
          TONE_CLASSES[tone],
        )}
      >
        <Icon className="size-3.5" aria-hidden={true} />
        <span className="sr-only">{label}</span>
      </span>
    </HoverTip>
  );
}

function CallLogRow({
  log,
  showOrg,
  org,
  orgName,
  zone,
  active,
  linkSearch,
}: {
  log: CallLog;
  showOrg: boolean;
  /** The organisation's board row, for its identity plate. */
  org?: BoardRow;
  orgName?: string;
  zone?: string;
  active: boolean;
  linkSearch: string;
}) {
  // One truncated line, so the number is never broken inside itself.
  const spoken = spokenBadge(log.languages);
  const sub = [log.caller_company || log.contact_company, formatPhone(log.caller_id)].filter(Boolean).join(" · ");
  const transfer = lastTransferOutcome(log);
  const disp = DISPOSITIONS[log.disposition] ?? { label: log.disposition, tone: "neutral" as const, description: "" };
  const DispIcon = DISPOSITION_ICONS[log.disposition] ?? CheckCircle2Icon;
  const afterHours = log.transfer_attempts?.some((a) => a.after_hours) ?? false;
  return (
    <TableRow
      aria-current={active ? "true" : undefined}
      data-state={active ? "selected" : undefined}
      className="relative focus-within:bg-muted/50"
    >
      <TableCell className={cn(COL.first, "whitespace-nowrap text-muted-foreground tabular-nums")}>
        {formatDateTime(log.started_at, zone)}
      </TableCell>
      <TableCell className="max-w-52">
        {/* Stretched link: the whole row opens the call; the ring is drawn on the row-sized ::after. */}
        <Link
          to={`/call-logs/${log.id}${linkSearch}`}
          data-call-id={log.id}
          className="block truncate font-medium after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring"
        >
          {log.caller_name || "Unknown caller"}
        </Link>
        {sub && <span className="block truncate text-xs text-muted-foreground">{sub}</span>}
      </TableCell>
      {showOrg && (
        <TableCell className={cn(COL.org, "max-w-36")}>
          <OrgPlate row={org} fallbackName={orgName} />
        </TableCell>
      )}
      <TableCell className={cn(COL.lgOnly, "max-w-28 truncate font-mono text-xs")}>{log.reference_number || "—"}</TableCell>
      <TableCell className={cn(COL.lgOnly, "max-w-36 truncate")}>{callReasonLabel(log.intent_detected)}</TableCell>
      <TableCell>
        <span className="inline-flex flex-wrap items-center gap-1">
          <OutcomeIcon
            icon={DispIcon}
            tone={disp.tone}
            label={disp.label}
            hint={disp.description ? `${disp.label} — ${disp.description}` : disp.label}
          />
          {log.is_test && (
            <OutcomeIcon icon={FlaskConicalIcon} tone="neutral" label="Test" hint="Test — Test call placed from Setup" />
          )}
          {log.kind === "meeting" && (
            <OutcomeIcon icon={UsersIcon} tone="neutral" label="Meeting" hint="Meeting — Call became a conference meeting" />
          )}
          {log.flagged && (
            <OutcomeIcon
              icon={ShieldAlertIcon}
              tone="warning"
              label="Asked for instructions"
              hint="Asked for instructions — Caller probed for the receptionist's rules"
            />
          )}
          {log.spam_reason && (
            <OutcomeIcon
              icon={OctagonAlertIcon}
              tone="warning"
              label="Likely spam"
              hint={`Likely spam — ${SPAM_REASONS[log.spam_reason] ?? "Flagged by spam detection"}`}
            />
          )}
          {/* Likely spam: block it from the row, above the row's stretched link. */}
          {log.spam_reason && <BlockCallerButton call={log} compact />}
          {log.needs_attention && (
            <OutcomeIcon
              icon={TriangleAlertIcon}
              tone="danger"
              label="Needs attention"
              hint="Needs attention — Caller was frustrated or stuck"
            />
          )}
          {spoken && <OutcomeIcon icon={LanguagesIcon} tone="neutral" label={spoken} hint={spoken} />}
          {afterHours && (
            <OutcomeIcon icon={MoonIcon} tone="info" label="After hours" hint="Transferred after office hours" />
          )}
          {log.caller_line_type === "landline" && (
            <OutcomeIcon icon={PhoneIcon} tone="neutral" label="Landline" hint="Landline caller" />
          )}
          {log.caller_line_type === "international" && (
            <OutcomeIcon icon={GlobeIcon} tone="neutral" label="International" hint="International caller" />
          )}
          {transfer && (
            <>
              {" "}
              <OutcomeIcon icon={InfoIcon} tone="neutral" label={transfer} hint={transfer} />
            </>
          )}
        </span>
      </TableCell>
      <TableCell className="whitespace-nowrap tabular-nums">
        {log.transferred_to_extension ? (
          <>
            {log.transferred_to_extension}
            {log.transfer_warm && <span className="ml-1 text-xs text-muted-foreground">(warm)</span>}
          </>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </TableCell>
      <TableCell className={cn(COL.last, "whitespace-nowrap text-right text-muted-foreground")}>
        <DurationWithTooltip seconds={log.duration_seconds} />
      </TableCell>
    </TableRow>
  );
}

function DurationWithTooltip({ seconds }: { seconds: number | null | undefined }) {
  const value = Math.max(0, seconds ?? 0);
  const formatted = formatDuration(value);
  const detail =
    value === 0
      ? "Time spent: 0s (no talk time recorded)"
      : value >= 60
        ? `Time spent: ${formatted} (${value}s total)`
        : `Time spent: ${formatted}`;
  return (
    <HoverTip tip={detail} align="end">
      <span tabIndex={0} className="inline-flex rounded focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">
        <DurationBar seconds={seconds} />
      </span>
    </HoverTip>
  );
}
