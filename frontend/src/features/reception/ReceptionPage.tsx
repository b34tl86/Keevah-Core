import { useQuery } from "@tanstack/react-query";
import { BellIcon, KeyboardIcon, MonitorIcon } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { useUser } from "@/auth/auth";
import { PageHeader } from "@/components/common/PageHeader";
import { appointmentsQuery } from "@/features/appointments/api";
import { LiveCallDialog } from "@/features/dashboard/LiveCallDialog";
import { MessagesToReturn } from "@/features/dashboard/MessagesToReturn";
import { SectionHead } from "@/features/dashboard/SectionHead";
import { useLiveCallsContext } from "@/features/live/LiveCallsProvider";
import { useNow } from "@/hooks/use-now";
import { can } from "@/lib/capabilities";
import { clockIn, dayLineIn, parseUtc, pluralize } from "@/lib/format";
import { useAlertPrefs } from "./alert-prefs";
import { liveContextQuery } from "./api";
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
  const ordered = useMemo(() => receptionOrder(live.calls, now), [live.calls, now]);
  const selected = ordered.find((c) => c.call_uuid === open) ?? null;
  const [prefs] = useAlertPrefs(user);
  const context = useQuery({ ...liveContextQuery(tenantId), enabled: tenantId !== undefined && live.calls.length > 0 });
  const help = useShortcutHelp();
  const [bigScreen, setBigScreen] = useState(false);
  useReceptionShortcuts(help.show);
  const urgent = ordered.filter((c) => c.needs_attention).length;
  const red = ordered.filter((c) => waitLevel(c, waitSeconds(c, now)) === "red").length;

  useEffect(() => setHomeView("reception"), []);
  // A notification's link names the call to open; once it is open the address needn't keep it.
  useEffect(() => {
    if (params.has("call")) setParams({}, { replace: true });
  }, [params, setParams]);

  const alertsOn = [prefs.chime && "chime on", prefs.notify && "notifications on"].filter(Boolean).join(", ");
  return (
    <div className="space-y-8">
      <PageHeader
        title="Reception"
        description={`${dayLineIn(zone, now)}, ${clockIn(zone, now).time}. ${user.active?.tenant_name ?? ""}`}
        actions={
          <div className="flex flex-wrap items-center gap-3">
            <Link
              to="/account#alerts"
              className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
            >
              <BellIcon className="size-4" aria-hidden="true" />
              Alerts: {alertsOn || "off"}
            </Link>
            <button
              type="button"
              onClick={help.show}
              className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
            >
              <KeyboardIcon className="size-4" aria-hidden="true" />
              Shortcuts
            </button>
            <button
              type="button"
              onClick={() => setBigScreen(true)}
              className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
            >
              <MonitorIcon className="size-4" aria-hidden="true" />
              Big screen
            </button>
            <ViewSwitch current="reception" />
          </div>
        }
      />

      <section aria-labelledby="reception-live" className="space-y-3">
        <SectionHead
          id="reception-live"
          title="Live calls"
          note={
            live.calls.length
              ? `${live.calls.length} on the line${urgent ? `, ${urgent} need${urgent === 1 ? "s" : ""} you` : ""}`
              : undefined
          }
        />
        <span role="status" className="sr-only">
          {live.status === "live"
            ? `${pluralize(live.calls.length, "call")} on the line${urgent ? `, ${urgent} needing attention` : ""}${red ? `, ${red} waiting a long time` : ""}`
            : ""}
        </span>
        {ordered.length ? (
          <ul className="space-y-2.5">
            {ordered.map((call) => (
              <li key={call.call_uuid}>
                <ReceptionCall call={call} context={context.data?.[call.call_uuid]} onOpen={() => setOpen(call.call_uuid)} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="rounded-md border bg-card px-4 py-6 text-sm text-muted-foreground">
            <span className="font-medium text-foreground">No calls on the line.</span> A caller appears here as soon as
            Keeva answers, with how long they have waited and what to do about it.
          </p>
        )}
      </section>

      {can(user, "calls.view") && <HungUp tenantId={tenantId} />}

      <div className="grid gap-8 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <MessagesToReturn scope={{ tenant_id: tenantId }} zone={zone} canMark={can(user, "calls.mark_returned")} />
        {user.active?.appointments_enabled && can(user, "appointments.view") && tenantId !== undefined && (
          <TodaysAppointments tenantId={tenantId} zone={zone} />
        )}
      </div>

      {bigScreen && <BigScreen calls={live.calls} onClose={() => setBigScreen(false)} />}
      <ShortcutHelp open={help.open} onOpenChange={help.setOpen} />
      <LiveCallDialog call={selected} open={selected !== null} onOpenChange={(o) => !o && setOpen(null)} />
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
      <div className="overflow-hidden rounded-md border bg-card">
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
