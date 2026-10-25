import { Skeleton } from "@/components/ui/skeleton";
import type { BoardRow } from "@/features/board/api";
import { DayStrip } from "@/features/board/DayStrip";
import { cityOf, LocalClock, StatusWord } from "@/features/board/parts";
import { useNow } from "@/hooks/use-now";

/**
 * The organisation's row from the board at page scale: who answers, the local time, open or closed, and
 * today's 24-hour strip. The headline numbers below it carry the figures.
 */
export function OrganisationBand({ row }: { row?: BoardRow }) {
  const now = useNow();
  if (!row) return <Skeleton className="h-28 w-full" aria-hidden="true" />;
  return (
    <section aria-label="Today" className="space-y-4 rounded-md border bg-card p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-8 gap-y-2">
        <p className="text-sm text-muted-foreground">
          {[row.receptionist_name && `${row.receptionist_name} answers`, `${row.ai_voice} voice`, cityOf(row.time_zone)]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
          <LocalClock zone={row.time_zone} now={now} />
          <StatusWord row={row} now={now} inline />
        </div>
      </div>
      <DayStrip
        hours={row.hours_today}
        hoursSet={row.hours_set}
        callTimes={row.call_times_today}
        zone={row.time_zone}
        now={now}
        scale
      />
    </section>
  );
}
