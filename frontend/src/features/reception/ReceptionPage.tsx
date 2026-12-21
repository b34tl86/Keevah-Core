import { useQuery } from "@tanstack/react-query";
import { BellIcon, KeyboardIcon, MonitorIcon } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { useUser } from "@/auth/auth";
import { cn } from "cn";
import { useDocumentTitle } from "@/components/common/PageHeader";
import { appointmentsQuery } from "@/features/appointments/api";
import { LiveCallDialog } from "@/features/dashboard/LiveCallDialog";
import { MessagesToReturn } from "@/features/dashboard/MessagesToReturn";
import { SectionHead } from "@/features/dashboard/SectionHead";
import { useLiveCallsContext } from "@/features/live/LiveCallsProvider";
import { useNow } from "@/hooks/use-now";
import { can } from "@/lib/capabilities";
import { clockIn, dayLineIn, formatClock, parseUtc, pluralize } from "@/lib/format";
import { useAlertPrefs } from "./alert-prefs";
import { liveContextQuery, withContactCompanies } from "./api";
import { BigScreen } from "./BigScreen";
import { HungUp } from "./HungUp";
import { ReceptionCall } from "./ReceptionCall";
import { ShortcutHelp, useReceptionShortcuts, useShortcutHelp } from "./shortcuts";
import { ViewSwitch } from "./ViewSwitch";
import { setHomeView } from "./home-view";
import { receptionOrder, waitLevel, waitSeconds } from "./wait";

/**
 * "/reception": the page a receptionist works from. Live calls come first and fill the width, in the order that
 * matters (needs attention, then the longest wait); messages to return and today's appointments follow. Admins can
 * switch between this and the dashboard, and the choice is remembered.
 */
export function ReceptionPage() {
  const user = useUser();
  // Anyone who can't see live calls has nothing to do here (the sidebar doesn't offer it either).
  return can(user, "dashboard.view") && !user.is_super_admin ? <Reception /> : <Navigate to="/" replace />;
}

function Reception() {
  const user = useUser();
  const live = useLiveCallsContext();
  const now = useNow();
  const [params, setParams] = useSearchParams();
  const [open, setOpen] = useState<string | null>(params.get("call"));
  const zone = user.time_zone || "UTC";
  const tenantId = user.active?.tenant_id;
  const context = useQuery({ ...liveContextQuery(tenantId), enabled: tenantId !== undefined && live.calls.length > 0 });
  const ordered = useMemo(
    () => receptionOrder(withContactCompanies(live.calls, context.data), now),
    [live.calls, context.data, now],
  );
  const selected = ordered.find((c) => c.call_uuid === open) ?? null;
  const [prefs] = useAlertPrefs(user);
  const help = useShortcutHelp();
  const [bigScreen, setBigScreen] = useState(false);
  useReceptionShortcuts(help.show);
  const urgent = ordered.filter((c) => c.needs_attention).length;
  const red = ordered.filter((c) => waitLevel(c, waitSeconds(c, now)) === "red").length;

  useDocumentTitle("Reception");
  useEffect(() => setHomeView("reception"), []);
  // A notification's link names the call to open; once it is open the address needn't keep it.
  useEffect(() => {
    if (params.has("call")) setParams({}, { replace: true });
  }, [params, setParams]);

  const alertsOn = [prefs.chime && "chime on", prefs.notify && "notifications on"].filter(Boolean).join(", ");
  const longest = ordered.reduce((m, c) => Math.max(m, waitSeconds(c, now) ?? 0), 0);
  const tool = "inline-flex min-h-8 items-center gap-1.5 rounded-md px-2 text-sm text-muted-foreground hover:text-foreground";
  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-center gap-x-6 gap-y-3 rounded-lg border bg-card px-4 py-3">
        <div className="min-w-0">
          <h1 className="font-heading text-xl leading-tight font-semibold tracking-[-0.01em]">Reception</h1>
          <p className="text-xs text-muted-foreground tabular-nums">
            {dayLineIn(zone, now)}, {clockIn(zone, now).time}
            {user.active?.tenant_name ? ` · ${user.active.tenant_name}` : ""}
          </p>
        </div>
        <dl className="flex gap-5 text-sm">
          <Figure value={String(live.calls.length)} label="on the line" />
          <Figure value={String(urgent)} label="need you" hot={urgent > 0} />
          <Figure value={longest ? formatClock(longest) : "–"} label="longest wait" hot={red > 0} />
        </dl>
        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          <Link to="/account#alerts" className={tool}>
            <BellIcon className="size-4" aria-hidden="true" />
            Alerts: {alertsOn || "off"}
          </Link>
          <button type="button" onClick={help.show} className={tool}>
            <KeyboardIcon className="size-4" aria-hidden="true" />
            Shortcuts
          </button>
          <button type="button" onClick={() => setBigScreen(true)} className={cn(tool, "border text-foreground")}>
            <MonitorIcon className="size-4" aria-hidden="true" />
            Big screen
          </button>
          <ViewSwitch current="reception" />
        </div>
      </header>

      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
        <section aria-labelledby="reception-live" className="min-w-0 space-y-2">
          <SectionHead
            id="reception-live"
            title="Live calls"
            note={live.calls.length ? "longest wait first" : undefined}
          />
          <span role="status" className="sr-only">
            {live.status === "live"
              ? `${pluralize(live.calls.length, "call")} on the line${urgent ? `, ${urgent} needing attention` : ""}${red ? `, ${red} waiting a long time` : ""}`
              : ""}
          </span>
          {ordered.length ? (
            <div className="overflow-hidden rounded-lg border bg-card">
              <div
                aria-hidden="true"
                className="hidden gap-x-4 bg-board-head px-4 py-2.5 text-xs font-semibold tracking-[0.06em] text-board-head-foreground uppercase sm:grid sm:grid-cols-[8.25rem_minmax(0,1fr)_12rem]"
              >
                <span>Wait</span>
                <span>Caller</span>
                <span>Do</span>
              </div>
              <ul className="divide-y divide-board-rule">
                {ordered.map((call) => (
                  <li key={call.call_uuid}>
                    <ReceptionCall call={call} context={context.data?.[call.call_uuid]} onOpen={() => setOpen(call.call_uuid)} />
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <p className="rounded-lg border bg-card px-4 py-6 text-sm text-muted-foreground">
              <span className="font-medium text-foreground">No calls on the line.</span> A caller appears here as soon as
              Keeva answers, with how long they have waited and what to do about it.
            </p>
          )}
        </section>

        <aside className="min-w-0 space-y-6 lg:sticky lg:top-20">
          <MessagesToReturn scope={{ tenant_id: tenantId }} zone={zone} canMark={can(user, "calls.mark_returned")} />
          {user.active?.appointments_enabled && can(user, "appointments.view") && tenantId !== undefined && (
            <TodaysAppointments tenantId={tenantId} zone={zone} />
          )}
          {can(user, "calls.view") && <HungUp tenantId={tenantId} />}
        </aside>
      </div>

      {bigScreen && <BigScreen calls={live.calls} onClose={() => setBigScreen(false)} />}
      <ShortcutHelp open={help.open} onOpenChange={help.setOpen} />
      <LiveCallDialog call={selected} open={selected !== null} onOpenChange={(o) => !o && setOpen(null)} />
    </div>
  );
}

function Figure({ value, label, hot }: { value: string; label: string; hot?: boolean }) {
  return (
    <div className="border-l border-board-rule pl-4 first:border-l-0 first:pl-0">
      <dd className={cn("order-first text-xl leading-none font-semibold tabular-nums", hot && "text-tone-danger-fg")}>{value}</dd>
      <dt className="mt-1 text-xs text-muted-foreground">{label}</dt>
    </div>
  );
}

function TodaysAppointments({ tenantId, zone }: { tenantId: number; zone: string }) {
  const now = useNow();
  const list = useQuery(appointmentsQuery({ tenant_id: tenantId, when: "upcoming" }));
  const today = dayLineIn(zone, now);
  const items = (list.data?.items ?? []).filter((a) => {
    const at = parseUtc(a.start_at);
    return a.status === "booked" && at !== null && dayLineIn(zone, at) === today;
  });
  return (
    <section aria-labelledby="reception-appointments" className="min-w-0 space-y-3">
      <SectionHead id="reception-appointments" title="Today's appointments" note={items.length ? `${items.length} left` : undefined}>
        <Link to="/appointments" className="text-sm font-medium">
          All appointments
        </Link>
      </SectionHead>
      <div className="overflow-hidden rounded-lg border bg-card">
        {list.isPending ? (
          <p className="px-4 py-6 text-sm text-muted-foreground">Loading…</p>
        ) : items.length === 0 ? (
          <p className="px-4 py-6 text-sm text-muted-foreground">Nothing else booked for today.</p>
        ) : (
          <ul className="divide-y divide-board-rule">
            {items.map((a) => (
              <li key={a.id} className="px-4 py-3">
                <p className="font-medium">
                  {clockIn(zone, parseUtc(a.start_at)!).time} · {a.type_name}
                </p>
                <p className="text-sm text-muted-foreground">{a.caller_name || a.caller_number || "Unknown caller"}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
