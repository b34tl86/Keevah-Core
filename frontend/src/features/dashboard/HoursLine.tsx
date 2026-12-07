import { ChevronDownIcon } from "lucide-react";
import { useId, useState } from "react";
import { cn } from "cn";
import type { BoardRow } from "@/features/board/api";
import { DayStrip } from "@/features/board/DayStrip";
import { StatusWord } from "@/features/board/parts";
import { useNow } from "@/hooks/use-now";
import { OrganisationBand } from "./OrganisationBand";

/**
 * Phones: the organisation's hours on one line ("Open · until 21:00" and today's strip, without its scale).
 * Pressing it opens the full band beneath, which on phones is the hours section.
 */
export function HoursLine({ row }: { row?: BoardRow }) {
  const now = useNow();
  const [open, setOpen] = useState(false);
  const id = useId();
  if (!row) return <OrganisationBand row={row} />;
  return (
    <div>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
        className="flex min-h-11 w-full items-center gap-3 rounded-md border bg-card px-3 py-2 text-start focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
      >
        <StatusWord row={row} now={now} inline />
        <span className="min-w-0 flex-1">
          <DayStrip hours={row.hours_today} hoursSet={row.hours_set} callTimes={row.call_times_today} zone={row.time_zone} now={now} />
        </span>
        <ChevronDownIcon aria-hidden="true" className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} />
      </button>
      <div id={id} hidden={!open} className="mt-3">
        {open && <OrganisationBand row={row} />}
      </div>
    </div>
  );
}
