import { useQuery } from "@tanstack/react-query";
import { ToneBadge } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTimeWithZone } from "@/lib/format";
import type { Tone } from "@/lib/status";
import { deliveriesQuery, type Delivery, type DeliveryRecipient, type DeliveryResult } from "./api";

const RESULTS: Record<DeliveryResult, { label: string; tone: Tone }> = {
  sent: { label: "Sent", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  not_sent: { label: "Not sent", tone: "warning" },
};

/** Who the email was for, in words. A department is named the way people say it: "Sales department". */
function recipientLabel(who: DeliveryRecipient | null): string {
  if (!who) return "Unknown recipient";
  if (who.type === "org") return "Your organisation's summary address";
  if (who.type === "department") {
    const name = who.name.replace(/_/g, " ");
    return `${name.charAt(0).toUpperCase()}${name.slice(1)} department`;
  }
  return who.name;
}

/** Every email about this call, one row per recipient, newest first. */
export function DeliveryHistory({ callId, zone }: { callId: number; zone?: string | null }) {
  const history = useQuery(deliveriesQuery(callId));
  const items = history.data?.items;

  return (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold">Emails about this call</h3>
      {history.isPending ? (
        <Skeleton className="h-10" aria-hidden="true" />
      ) : history.isError ? (
        <p role="alert" className="text-sm text-muted-foreground">
          Couldn't load the emails about this call.
        </p>
      ) : !items || items.length === 0 ? (
        <p className="text-sm text-muted-foreground">No emails about this call yet.</p>
      ) : (
        <ul className="divide-y rounded-lg border">
          {items.map((item, index) => (
            <DeliveryRow key={index} item={item} zone={zone} />
          ))}
        </ul>
      )}
    </section>
  );
}

function DeliveryRow({ item, zone }: { item: Delivery; zone?: string | null }) {
  const result = RESULTS[item.result] ?? { label: item.result, tone: "neutral" as Tone };
  return (
    <li className="space-y-1 px-3 py-2 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <span className="font-medium wrap-break-word">{recipientLabel(item.intended)}</span>
        <ToneBadge tone={result.tone}>{result.label}</ToneBadge>
      </div>
      <div className="text-muted-foreground wrap-break-word">
        <time dateTime={item.at}>{formatDateTimeWithZone(item.at, zone)}</time>
        {item.by && ` · by ${item.by}`}
        {item.to && <> · <span>{item.to}</span></>}
      </div>
      {item.reason && <p className="text-muted-foreground wrap-break-word">{item.reason}</p>}
      {item.changed && <p className="font-medium text-tone-warning-fg">This address has changed since</p>}
    </li>
  );
}
