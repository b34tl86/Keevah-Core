import { cn } from "cn";
import type { KnowledgeStatus } from "@/types/api";
import { stateOf, type StateTone } from "./format";

const DOT: Record<StateTone, string> = {
  success: "bg-tone-success-fg",
  warning: "bg-tone-warning-fg",
  danger: "bg-tone-danger-fg",
  neutral: "bg-muted-foreground/60",
};
const WORD: Record<StateTone, string> = {
  success: "text-tone-success-fg",
  warning: "text-tone-warning-fg",
  danger: "text-tone-danger-fg",
  neutral: "text-muted-foreground",
};

/** A state as a dot and a plain word ("Ready", "Reading…"), with the API's detail line beneath when there is one. */
export function StateLine({
  item,
  className,
}: {
  item: { status: KnowledgeStatus; is_reading?: boolean; status_detail: string | null };
  className?: string;
}) {
  const { label, tone } = stateOf(item);
  // "Reading…" over "Reading… 3 of about 6 pages" (or "Updating… …") says it twice: keep only the progress.
  const detail = label === "Reading…" ? item.status_detail?.replace(/^(Reading|Updating)…\s*/, "") : item.status_detail;
  return (
    <span className={cn("inline-flex min-w-0 items-start gap-2", className)}>
      {/* A still dot: nothing on this page moves. */}
      <span aria-hidden="true" className={cn("mt-[0.45em] size-2 shrink-0 rounded-full", DOT[tone])} />
      <span className="grid min-w-0">
        <span className={cn("font-semibold", WORD[tone])}>{label}</span>
        {detail && (
          <span className="text-xs whitespace-normal text-muted-foreground tabular-nums [overflow-wrap:anywhere]">
            {detail}
          </span>
        )}
      </span>
    </span>
  );
}
