import { CheckIcon, PhoneIcon } from "lucide-react";
import { Link } from "react-router";
import { cn } from "cn";
import { SwipeRow, type RowAction } from "@/components/common/SwipeRow";
import { DispositionBadge, FlaggedBadge, MeetingBadge, NeedsAttentionBadge, SpamBadge, SpokenBadge, TestBadge } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { callReasonLabel } from "@/lib/callReasons";
import { formatDateTime, formatDuration } from "@/lib/format";
import { formatPhone } from "@/lib/phone";
import type { CallLog } from "@/types/api";
import { callBackNumber } from "./call-back";
import { spokenBadge } from "./language";
import { useMarkReturned } from "./use-mark-returned";

/** Three row-shaped placeholders while the first page loads. */
export function CallLogRowsSkeleton() {
  return (
    <ul aria-hidden="true" className="divide-y divide-board-rule">
      {Array.from({ length: 3 }, (_, i) => (
        <li key={i}>
          <Skeleton className="h-16 w-full rounded-none" />
        </li>
      ))}
    </ul>
  );
}

/** The calls on a phone: one line each, with swipe actions (Call back, Mark returned) and a menu with the same. */
export function CallLogRows({
  rows,
  zone,
  linkSearch = "",
  activeId,
  canMark,
  busy = false,
}: {
  rows: CallLog[];
  /** The zone to show times in; omitted: the signed-in user's own. */
  zone?: string;
  linkSearch?: string;
  activeId?: string;
  canMark: boolean;
  busy?: boolean;
}) {
  const markReturned = useMarkReturned();
  return (
    <ul aria-busy={busy || undefined} className={cn("divide-y divide-board-rule transition-opacity", busy && "opacity-60")}>
      {rows.map((log) => {
        const number = callBackNumber(log);
        const actions: RowAction[] = [];
        if (number) actions.push({ label: "Call back", icon: PhoneIcon, href: `tel:${number}` });
        if (log.disposition === "voicemail" && !log.returned_at && canMark) {
          // useMarkReturned has already shown the error toast when this rejects.
          actions.push({ label: "Mark returned", icon: CheckIcon, onSelect: () => void markReturned(log).catch(() => {}) });
        }
        const name = log.caller_name || "Unknown caller";
        const company = log.caller_company || log.contact_company;
        const spoken = spokenBadge(log.languages);
        return (
          <SwipeRow key={log.id} name={log.caller_name || formatPhone(log.caller_id) || "this call"} actions={actions}>
            <Link
              to={`/call-logs/${log.id}${linkSearch}`}
              data-call-id={log.id}
              aria-current={activeId === String(log.id) ? "true" : undefined}
              className={cn(
                "flex min-h-16 items-center gap-3 ps-4 pe-1 py-2 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
                activeId === String(log.id) && "bg-muted/50",
              )}
            >
              <span className="min-w-0 flex-1">
                <span className="flex items-baseline gap-2">
                  <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{formatDateTime(log.started_at, zone)}</span>
                  <span className="truncate font-medium">{name}</span>
                </span>
                {company && <span className="block truncate text-xs text-muted-foreground">{company}</span>}
                <span className="block truncate text-sm text-muted-foreground">{callReasonLabel(log.intent_detected)}</span>
              </span>
              <span className="flex max-w-[45%] shrink-0 flex-col items-end gap-1">
                <span className="flex flex-wrap items-center justify-end gap-1">
                  <DispositionBadge value={log.disposition} />
                  {log.is_test && <TestBadge />}
                  {log.kind === "meeting" && <MeetingBadge />}
                  {log.flagged && <FlaggedBadge />}
                  {log.spam_reason && <SpamBadge />}
                  {log.needs_attention && <NeedsAttentionBadge />}
                  {spoken && <SpokenBadge text={spoken} />}
                </span>
                <span className="text-xs text-muted-foreground tabular-nums">{formatDuration(log.duration_seconds)}</span>
              </span>
            </Link>
          </SwipeRow>
        );
      })}
    </ul>
  );
}
