// On a call's record: the appointments that call booked, moved or cancelled. Shows nothing when there are none
// (or they can't be loaded): it's a footnote to the call, not something to wait for.
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { useUser } from "@/auth/auth";
import { ToneBadge } from "@/components/common/badges";
import { can } from "@/lib/capabilities";
import { appointmentsQuery } from "./api";
import { formatWhen, onThisCall, STATUS_LABELS } from "./format";

export function CallAppointments({
  callId,
  callUuid,
  tenantId,
}: {
  callId: number;
  callUuid: string | null;
  tenantId: number;
}) {
  const user = useUser();
  const allowed = can(user, "appointments.view");
  const list = useQuery({
    ...appointmentsQuery({ tenant_id: tenantId, when: "all", call_id: callId }),
    enabled: allowed,
    staleTime: 60_000,
  });
  const items = list.data?.items ?? [];
  if (!allowed || items.length === 0) return null;
  const listPath = user.is_super_admin ? `/appointments?tenant_id=${tenantId}&when=all` : "/appointments?when=all";

  return (
    <section aria-labelledby="call-appointments-heading" className="space-y-2">
      <h3 id="call-appointments-heading" className="text-sm font-semibold">
        Appointments
      </h3>
      <ul className="divide-y rounded-lg border">
        {items.map((a) => {
          const happened = onThisCall(a, callUuid);
          return (
            <li key={a.id} className="space-y-0.5 px-3 py-2">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="font-medium wrap-break-word">{a.type_name}</span>
                <span className="text-muted-foreground tabular-nums">{formatWhen(a.start_at, a.time_zone)}</span>
                <ToneBadge tone={a.status === "booked" ? "success" : "neutral"}>{STATUS_LABELS[a.status] ?? a.status}</ToneBadge>
              </div>
              {happened.length > 0 && (
                <p className="text-sm text-muted-foreground">On this call: {happened.join(", then ")}</p>
              )}
            </li>
          );
        })}
      </ul>
      <p className="text-sm">
        <Link to={listPath}>All appointments</Link>
      </p>
    </section>
  );
}
