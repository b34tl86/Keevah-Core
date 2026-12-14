import { useQuery } from "@tanstack/react-query";
import { Building2Icon, PlusIcon, SlidersHorizontalIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { useIsMobile } from "@/hooks/use-mobile";
import { PageHeader } from "@/components/common/PageHeader";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cityOf } from "@/features/board/parts";
import { ViewSwitch } from "@/features/reception/ViewSwitch";
import { useLiveCallsContext, useOnCallEnded } from "@/features/live/LiveCallsProvider";
import { SetupBanner } from "@/features/setup/SetupBanner";
import { pluralize } from "@/lib/format";
import { SETTINGS_CAPS } from "@/components/layout/nav";
import { can, canAny } from "@/lib/capabilities";
import type { LiveCall } from "@/types/api";
import { AlertStrip } from "./AlertStrip";
import { dashboardQuery, dashboardStatusQuery, recentCallsQuery } from "./api";
import { BusiestTimes } from "./BusiestTimes";
import { ByOrganisation } from "./ByOrganisation";
import { CallOutcomes } from "./CallOutcomes";
import { CallsChart } from "./CallsChart";
import { DateRangePicker, HEADER_CONTROL } from "./DateRangePicker";
import { HeadlineNumbers } from "./HeadlineNumbers";
import { HoursLine } from "./HoursLine";
import { LiveCalls } from "./LiveCalls";
import { MessagesToReturn } from "./MessagesToReturn";
import { OrganisationBand } from "./OrganisationBand";
import { PeriodMenu } from "./PeriodMenu";
import { describePeriod, usePeriod } from "./period";
import { PutThrough } from "./PutThrough";
import { RecentCalls } from "./RecentCalls";
import { ServerStatusPanel } from "./ServerStatusPanel";
import { StatusPill } from "./StatusPill";
import { UpdatedAgo } from "./UpdatedAgo";
import { UpdateNotice } from "./UpdateNotice";
import { WhatCallersWanted } from "./WhatCallersWanted";

// From 1280px: a wide section beside a narrow one, two lists side by side, or three.
const ROW = "grid gap-6 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]";
const PAIR = "grid gap-6 xl:grid-cols-2";
const TRIO = "grid gap-6 xl:grid-cols-3";

/**
 * The dashboard for the chosen dates. A super admin on "/" sees the group: every organisation, server status
 * and a table by organisation; on /organisations/:tenantId, that one organisation. Everyone else sees their
 * own organisation, with server status only when the super admin has switched it on for them.
 */
export function DashboardPage() {
  const user = useUser();
  const params = useParams();
  const { search } = useLocation();
  const isSuper = user.is_super_admin;
  const tenantId = isSuper ? Number(params.tenantId) || null : (user.active?.tenant_id ?? null);
  const group = isSuper && tenantId === null;
  const [period, setPeriod] = usePeriod();
  const [summarizingCalls, setSummarizingCalls] = useState<Map<string, LiveCall>>(new Map());
  const knownCallsRef = useRef<Map<string, LiveCall>>(new Map());

  const onCallEnded = useCallback(
    (uuid: string) => {
      // The provider refreshes the numbers and the lists; this only keeps the call on screen while its summary is written.
      // Put the call into summarizingCalls so it doesn't vanish while backend summarization completes
      const lastKnown = knownCallsRef.current.get(uuid);
      if (lastKnown) {
        setSummarizingCalls((prev) => {
          const next = new Map(prev);
          next.set(uuid, { ...lastKnown, status: "ending" });
          return next;
        });
      }
    },
    [],
  );

  useOnCallEnded(onCallEnded);
  const live = useLiveCallsContext();
  const isMobile = useIsMobile();
  // The provider keeps an operator to the active organisation; on an organisation's own page, narrow to that one.
  const calls = useMemo(
    () => (isSuper && tenantId ? live.calls.filter((c) => c.tenant_id === tenantId) : live.calls),
    [isSuper, tenantId, live.calls],
  );

  // Remember the calls in view, so one that ends can stay on screen while its summary is written.
  useEffect(() => {
    for (const call of calls) {
      knownCallsRef.current.set(call.call_uuid, call);
    }
  }, [calls]);

  const dashboard = useQuery(dashboardQuery(period, isSuper ? tenantId : null));
  const data = dashboard.data;
  const status = useQuery(dashboardStatusQuery(Boolean(data?.server_status_visible)));
  // The header's pill and the alert strip read the same panel as the server status section.
  const serverStatus = data?.server_status_visible ? status.data : undefined;
  const scope = isSuper && tenantId ? { tenant_id: tenantId } : {};
  const recent = useQuery(recentCallsQuery(scope));
  const row = group ? undefined : data?.board.find((r) => r.id === tenantId);
  const liveCount = live.status === "live" ? calls.length : (data?.live_calls ?? 0);
  const organisations = useMemo(() => (data?.board ?? []).map((r) => ({ id: r.id, name: r.name })), [data?.board]);
  // Today's tile trends and busiest times stop at the current hour on these clocks: the organisation's, or every
  // one in the group.
  const zones = useMemo(
    () => (group ? (data?.board ?? []).map((r) => r.time_zone) : row ? [row.time_zone] : []),
    [group, data?.board, row],
  );
  const organisationNames = useMemo(
    () => (group ? new Map(organisations.map((o) => [o.id, o.name])) : undefined),
    [group, organisations],
  );
  // A member opens Settings at the first page they can use.
  const settingsLink = isSuper ? `/settings/receptionist?tenant_id=${tenantId}` : "/settings";
  const noOrganisations = group && data?.board.length === 0;
  // Admins, and the super admin on one organisation's dashboard, are reminded until its required setup is done.
  const setupTenantId = !group && can(user, "setup.run") ? tenantId : null;

  // Automatically retire summarizing calls once their completed record appears in recent logs
  useEffect(() => {
    if (!recent.data?.items.length || !summarizingCalls.size) return;
    const recentUuids = new Set(recent.data.items.map((i) => i.call_uuid).filter(Boolean));
    const toRemove: string[] = [];
    for (const [uuid] of summarizingCalls) {
      if (recentUuids.has(uuid)) {
        toRemove.push(uuid);
      }
    }
    if (toRemove.length) {
      const timer = setTimeout(() => {
        setSummarizingCalls((prev) => {
          const next = new Map(prev);
          for (const id of toRemove) next.delete(id);
          return next;
        });
      }, 4_000);
      return () => clearTimeout(timer);
    }
  }, [recent.data?.items, summarizingCalls]);

  const dates = describePeriod(period);
  const loading = <Skeleton className="h-72 w-full" aria-hidden="true" />;
  const failed = <ErrorState error={dashboard.error} onRetry={() => void dashboard.refetch()} />;
  const tiles = data ? (
    <HeadlineNumbers stats={data.stats} zones={zones} compact={isMobile} />
  ) : (
    // As tall as a row of tiles with their trends, so the page doesn't jump when the numbers arrive.
    !dashboard.isError && <Skeleton className="h-40 w-full" aria-hidden="true" />
  );
  // Busiest times needs two dates or more; a single date already has the hourly chart.
  const severalDays = Boolean(data?.stats.by_weekday_hour.length);

  return (
    <div className="space-y-6">
      {serverStatus && <AlertStrip panel={serverStatus} detailed={isSuper} />}
      {isSuper && <UpdateNotice />}
      <PageHeader
        title={group ? "Group dashboard" : (row?.name ?? user.active?.tenant_name ?? "Organisation")}
        aside={serverStatus && <StatusPill panel={serverStatus} />}
        description={
          <>
            <span>{group && data ? `${pluralize(data.board.length, "organisation")} · ${dates}` : dates}</span>
            {dashboard.dataUpdatedAt > 0 && (
              <>
                {" · "}
                <UpdatedAgo at={dashboard.dataUpdatedAt} />
              </>
            )}
          </>
        }
        back={isSuper && !group ? { to: `/${search}`, label: "Group dashboard" } : undefined}
        actions={
          // Phones: one period menu, then this page's action.
          <>
            {!isSuper && !isMobile && can(user, "dashboard.view") && <ViewSwitch current="dashboard" />}
            {isMobile ? <PeriodMenu value={period} onChange={setPeriod} /> : <DateRangePicker value={period} onChange={setPeriod} />}
            {group ? (
              <Button variant="outline" asChild className={HEADER_CONTROL}>
                <Link to="/settings/organisations">
                  <PlusIcon data-icon="inline-start" aria-hidden="true" />
                  New organisation
                </Link>
              </Button>
            ) : (
              canAny(user, SETTINGS_CAPS) && (
                <Button variant="outline" asChild className={HEADER_CONTROL}>
                  <Link to={settingsLink}>
                    <SlidersHorizontalIcon data-icon="inline-start" aria-hidden="true" />
                    Settings
                  </Link>
                </Button>
              )
            )}
          </>
        }
      />
      {setupTenantId !== null && <SetupBanner key={setupTenantId} tenantId={setupTenantId} isSuper={isSuper} />}
      {/* Phones: the hours on one line, then the messages to return; the full band opens under the line. */}
      {!group && (isMobile ? <HoursLine row={row} /> : <OrganisationBand row={row} />)}
      {!group && isMobile && (
        <MessagesToReturn scope={scope} zone={row?.time_zone} canMark={can(user, "calls.mark_returned")} />
      )}
      {noOrganisations ? (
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
          {/* On phones the live strip replaces the Live calls card. From 768px the tiles come first; from 1280px Live calls sits beside the chart. */}
          <div className={ROW}>
            {!isMobile && (
              <div className={cn("min-w-0 md:order-last xl:order-none xl:col-start-2", tiles ? "xl:row-start-2" : "xl:row-start-1")}>
                <LiveCalls
                  calls={calls}
                  liveCount={liveCount}
                  summarizingCalls={summarizingCalls}
                  status={live.status}
                  recentLogs={recent.data?.items}
                  organisationNames={organisationNames}
                />
              </div>
            )}
            {tiles && <div className="min-w-0 xl:col-span-2 xl:row-start-1">{tiles}</div>}
            <div className={cn("min-w-0 xl:col-start-1", tiles ? "xl:row-start-2" : "xl:row-start-1")}>
              {data ? (
                <CallsChart stats={data.stats} organisations={organisations} single={!group} zone={row?.time_zone} />
              ) : dashboard.isError ? (
                failed
              ) : (
                loading
              )}
            </div>
          </div>
          {group
            ? data && (
                <>
                  <ByOrganisation stats={data.stats} board={data.board} />
                  {severalDays ? (
                    <>
                      <div className={ROW}>
                        <BusiestTimes
                          grid={data.stats.by_weekday_hour}
                          firstDay={data.stats.first_day}
                          lastDay={data.stats.last_day}
                          includesToday={data.stats.includes_today}
                          zones={zones}
                          zoneNote="each organisation on its own clock"
                        />
                        <WhatCallersWanted intents={data.stats.intents} />
                      </div>
                      <div className={PAIR}>
                        <CallOutcomes outcomes={data.stats.outcomes} />
                        <PutThrough departments={data.stats.departments} people={data.stats.people} />
                      </div>
                    </>
                  ) : (
                    // A single date has the hourly chart and no busiest times, so the three lists share a row.
                    <div className={TRIO}>
                      <WhatCallersWanted intents={data.stats.intents} />
                      <CallOutcomes outcomes={data.stats.outcomes} />
                      <PutThrough departments={data.stats.departments} people={data.stats.people} />
                    </div>
                  )}
                </>
              )
            : (
                <>
                  <div className={ROW}>
                    {!isMobile && (
                      <MessagesToReturn scope={scope} zone={row?.time_zone} canMark={can(user, "calls.mark_returned")} />
                    )}
                    {data && <WhatCallersWanted intents={data.stats.intents} />}
                  </div>
                  <div className={ROW}>
                    {data && (
                      <div className="min-w-0 space-y-6">
                        <CallOutcomes outcomes={data.stats.outcomes} />
                        <PutThrough departments={data.stats.departments} people={data.stats.people} />
                      </div>
                    )}
                    {/* After How calls ended in the page (phones reach it before the long list); left of it on wide screens. */}
                    <div className="min-w-0 xl:order-first">
                      <RecentCalls
                        scope={scope}
                        zone={row?.time_zone}
                        settingsLink={
                          can(user, "settings.reception")
                            ? isSuper
                              ? `/settings/phone-system?tenant_id=${tenantId}#pbx`
                              : "/settings/phone-system#pbx"
                            : null
                        }
                      />
                    </div>
                  </div>
                  {data && (
                    <BusiestTimes
                      grid={data.stats.by_weekday_hour}
                      firstDay={data.stats.first_day}
                      lastDay={data.stats.last_day}
                      includesToday={data.stats.includes_today}
                      zones={zones}
                      zoneNote={row ? `${cityOf(row.time_zone)} time` : "on the organisation's clock"}
                    />
                  )}
                </>
              )}
        </>
      )}
      {data?.server_status_visible &&
        (status.data ? (
          <ServerStatusPanel panel={status.data} board={data.board} detailed={isSuper} />
        ) : status.isError ? (
          <p className="text-sm text-destructive" role="alert">
            Couldn't check the server status. It'll try again in a minute.
          </p>
        ) : (
          <Skeleton className="h-24 w-full" aria-hidden="true" />
        ))}
    </div>
  );
}
