import { Link } from "react-router";
import { cn } from "cn";
import { clockIn, minutesInZone, minutesOf, parseUtc } from "@/lib/format";
import type { BoardRow } from "./api";
import { RollingValue } from "./RollingValue";

/** "Asia/Dubai" → "Dubai", "America/Argentina/Buenos_Aires" → "Buenos Aires". */
export const cityOf = (zone: string) => (zone === "UTC" ? "UTC" : (zone.split("/").pop() ?? zone).replaceAll("_", " "));

/**
 * The same identity on every screen: the organisation's name, its receptionist and voice, and where it is.
 * A dot before the name means something needs attention; a link stretches over the whole row.
 */
export function IdentityPlate({ row, link, size = "row" }: { row: BoardRow; link?: string; size?: "row" | "page" }) {
  const trouble = row.failed_emails_24h ? "danger" : row.ai_problems_24h ? "warning" : null;
  const name = (
    <>
      {trouble && (
        <span
          aria-hidden="true"
          className={cn(
            "mr-2 inline-block size-2 -translate-y-px rounded-full align-middle",
            trouble === "danger" ? "bg-tone-danger-fg" : "bg-tone-warning-fg",
          )}
        />
      )}
      {row.name}
      {!row.is_active && <span className="ml-2 text-sm font-normal text-muted-foreground">(deactivated)</span>}
    </>
  );
  return (
    <div className="min-w-0">
      {link ? (
        <Link
          to={link}
          className="block truncate text-base font-semibold text-foreground no-underline after:absolute after:inset-0 hover:underline"
        >
          {name}
        </Link>
      ) : (
        <p className={cn("truncate font-semibold", size === "page" ? "text-[2rem] leading-tight tracking-[-0.02em]" : "text-base")}>
          {name}
        </p>
      )}
      <p className="truncate text-xs text-muted-foreground">
        {[row.receptionist_name, `${row.ai_voice} voice`, cityOf(row.time_zone)].filter(Boolean).join(" · ")}
      </p>
    </div>
  );
}

export function LocalClock({ zone, now, className }: { zone: string; now: number; className?: string }) {
  const { time, zone: short } = clockIn(zone, now);
  return (
    <span className={cn("inline-flex items-baseline gap-1.5", className)}>
      <time className="text-lg font-semibold tabular-nums">
        <RollingValue value={time} />
      </time>
      <span className="text-xs text-muted-foreground">{short}</span>
    </span>
  );
}

const TONE_TEXT = {
  success: "text-tone-success-fg",
  neutral: "text-muted-foreground",
} as const;

/** The status word and its remark: "Open" / "until 18:00", "Closed" / "reopens tomorrow at 09:00". */
export function openState(row: BoardRow, now: number): { label: string; remark?: string; tone: keyof typeof TONE_TEXT } {
  if (!row.is_active) return { label: "Deactivated", remark: "not answering calls", tone: "neutral" };
  if (!row.hours_set) return { label: "Always open", tone: "success" };
  if (row.open) {
    const minutes = minutesInZone(row.time_zone, now);
    const period = row.hours_today.find(([from = "", to = ""]) => minutesOf(from) <= minutes && minutes < minutesOf(to));
    return { label: "Open", remark: period ? `until ${period[1]}` : undefined, tone: "success" };
  }
  return { label: "Closed", remark: row.reopens ? `reopens ${row.reopens}` : undefined, tone: "neutral" };
}

export function StatusWord({ row, now, inline = false }: { row: BoardRow; now: number; inline?: boolean }) {
  const { label, remark, tone } = openState(row, now);
  return (
    <span className="inline-flex items-start gap-2">
      <span
        aria-hidden="true"
        className={cn("mt-[0.45em] size-2 shrink-0 rounded-full", tone === "success" ? "bg-tone-success-fg" : "bg-muted-foreground/60")}
      />
      <span className={cn(inline ? "inline-flex flex-wrap gap-x-1.5" : "grid")}>
        <span className={cn("font-semibold", TONE_TEXT[tone])}>
          <RollingValue value={label} />
        </span>
        {remark && (
          <span className="text-sm text-muted-foreground">
            {inline && <span aria-hidden="true">· </span>}
            <RollingValue value={remark} />
          </span>
        )}
      </span>
    </span>
  );
}

const dayFormatters = new Map<string, Intl.DateTimeFormat>();
function dayIn(zone: string, at: Date): string {
  let f = dayFormatters.get(zone);
  if (!f) {
    try {
      f = new Intl.DateTimeFormat("en-GB", { timeZone: zone, day: "numeric", month: "short" });
    } catch {
      f = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short" });
    }
    dayFormatters.set(zone, f);
  }
  return f.format(at);
}

/**
 * The last call in the organisation's own time: a time when it was today, with its zone as the local time column
 * has it ("18:11 GST"), so a super admin's own zone elsewhere can't be mistaken for it; a date otherwise.
 */
export function LastCall({ row }: { row: BoardRow }) {
  const at = parseUtc(row.last_call_at);
  if (!at) return <span className="text-muted-foreground">—</span>;
  const today = row.calls_today > 0;
  const clock = clockIn(row.time_zone, at);
  return (
    <span className="whitespace-nowrap">
      <time dateTime={row.last_call_at ?? undefined} className="tabular-nums">
        <RollingValue value={today ? clock.time : dayIn(row.time_zone, at)} />
      </time>
      {today && <span className="text-xs text-muted-foreground"> {clock.zone}</span>}
    </span>
  );
}

/** The identity plate at table scale, for lists outside the board (call logs): name, then who and where. */
export function OrgPlate({ row, fallbackName }: { row?: BoardRow; fallbackName?: string }) {
  if (!row) return <span className="text-muted-foreground">{fallbackName ?? "—"}</span>;
  return (
    <span className="grid min-w-0">
      <span className="truncate font-semibold text-foreground">{row.name}</span>
      <span className="truncate text-xs text-muted-foreground">
        {[row.receptionist_name, cityOf(row.time_zone)].filter(Boolean).join(" · ")}
      </span>
    </span>
  );
}
