import { ToneBadge } from "@/components/common/badges";
import { RowBody } from "@/components/common/RowBody";
import { formatDateTime } from "@/lib/format";
import type { AuditEvent } from "./api";
import { eventLabel, eventSummary, OUTCOMES } from "./describe";

/** The audit log on a phone: one read-only row per event. */
export function AuditRows({
  items,
  superActor,
  tenantNames,
}: {
  items: AuditEvent[];
  superActor: boolean;
  tenantNames: Map<number, string>;
}) {
  return (
    <ul aria-label="Audit log" className="divide-y divide-board-rule">
      {items.map((event) => {
        const who = event.actor_email ?? event.subject ?? "System";
        const outcome = OUTCOMES[event.outcome] ?? { label: event.outcome, tone: "neutral" as const };
        const org = superActor
          ? event.tenant_id === null
            ? "Platform"
            : (tenantNames.get(event.tenant_id) ?? `#${event.tenant_id}`)
          : null;
        return (
          <li key={event.id}>
            <RowBody
              primary={eventLabel(event.action)}
              secondary={eventSummary(event) || undefined}
              tertiary={`${formatDateTime(event.created_at)} · ${who}${org ? ` · ${org}` : ""}`}
              end={<ToneBadge tone={outcome.tone}>{outcome.label}</ToneBadge>}
            />
          </li>
        );
      })}
    </ul>
  );
}
