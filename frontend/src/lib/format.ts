// The one place values are formatted for display.

/**
 * Parse a backend timestamp as UTC. The REST API sends naive ISO strings ("2026-10-23T10:00:00",
 * SQLite stores no zone) and the SSE stream sends Python's str(datetime) ("2026-10-23 10:00:00",
 * sometimes with "+00:00"). Both are UTC.
 */
export function parseUtc(value: string | null | undefined): Date | null {
  if (!value) return null;
  let iso = value.trim().replace(" ", "T");
  if (!/(Z|[+-]\d{2}:?\d{2})$/i.test(iso)) iso += "Z";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** "1h 05m", "3m 07s", "42s", "0s". */
export function formatDuration(seconds: number | null | undefined): string {
  const total = Math.max(0, Math.round(seconds ?? 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h) return `${h}h ${String(m).padStart(2, "0")}m`;
  if (m) return `${m}m ${String(s).padStart(2, "0")}s`;
  return `${s}s`;
}

/** Elapsed clock for live calls and transcript offsets: "4:05", "1:02:33". */
export function formatClock(totalSeconds: number): string {
  const secs = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  const s = String(secs % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

export function elapsedSince(value: string | null | undefined, now: number): number {
  const started = parseUtc(value);
  return started ? Math.max(0, (now - started.getTime()) / 1000) : 0;
}

// Times are shown in the organisation's time zone; a super admin looking across organisations gets their own zone
// (My account), else UTC. AuthProvider sets it from /auth/me before any page renders. A page that knows better (a
// super admin's Call logs filtered to one organisation) passes that organisation's zone to the helpers instead.
const BASE = { hour: "2-digit", minute: "2-digit", hour12: false } as const;
const DAY = { year: "numeric", month: "short", day: "2-digit" } as const;

function formattersFor(timeZone: string) {
  return {
    timeZone,
    dateTime: new Intl.DateTimeFormat("en-GB", { timeZone, ...DAY, ...BASE }),
    time: new Intl.DateTimeFormat("en-GB", { timeZone, ...BASE }),
    date: new Intl.DateTimeFormat("en-GB", { timeZone, ...DAY }),
    zoneName: new Intl.DateTimeFormat("en-GB", { timeZone, timeZoneName: "short" }),
  };
}

const zoned = new Map<string, ReturnType<typeof formattersFor>>();
/** Formatters for an explicit zone (cached); an unknown zone falls back to the display zone. */
function formattersIn(zone: string | null | undefined) {
  if (!zone || zone === fmt.timeZone) return fmt;
  let found = zoned.get(zone);
  if (!found) {
    try {
      found = formattersFor(zone);
    } catch {
      return fmt;
    }
    zoned.set(zone, found);
  }
  return found;
}

let fmt = formattersFor("UTC");
const calendarDayFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", ...DAY });

export function setDisplayTimeZone(zone: string | null | undefined): void {
  const next = zone || "UTC";
  if (next === fmt.timeZone) return;
  try {
    fmt = formattersFor(next);
  } catch {
    fmt = formattersFor("UTC"); // a zone this browser doesn't know: UTC is still correct, just less local
  }
}

/** The zone's short name at that moment ("GST", "BST", "GMT+5:30", "UTC"); now if no date is given. */
export function zoneLabel(at: Date = new Date(), zone?: string | null): string {
  const f = formattersIn(zone);
  return f.zoneName.formatToParts(at).find((p) => p.type === "timeZoneName")?.value ?? f.timeZone;
}

/** "23 Oct 2026, 10:05" in the display time zone. */
export function formatDateTime(value: string | null | undefined, zone?: string | null): string {
  const date = parseUtc(value);
  return date ? formattersIn(zone).dateTime.format(date) : "—";
}

/** "23 Oct 2026, 10:05 GST": for a time shown on its own, away from a labelled column. */
export function formatDateTimeWithZone(value: string | null | undefined, zone?: string | null): string {
  const date = parseUtc(value);
  return date ? `${formattersIn(zone).dateTime.format(date)} ${zoneLabel(date, zone)}` : "—";
}

export function formatTime(value: string | null | undefined, zone?: string | null): string {
  const date = parseUtc(value);
  return date ? formattersIn(zone).time.format(date) : "—";
}

export function formatDate(value: string | null | undefined): string {
  const date = parseUtc(value);
  return date ? fmt.date.format(date) : "—";
}

/** A calendar day from a date filter ("2026-10-24") as "24 Oct 2026". No time zone applies to a day. */
export function formatCalendarDay(day: string): string {
  const date = parseUtc(`${day}T00:00:00`);
  return date ? calendarDayFmt.format(date) : day;
}

/** "billing_dispute" -> "Billing dispute". */
export function humanize(value: string | null | undefined): string {
  if (!value) return "—";
  const text = value.replace(/_/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function formatPercent(ratio: number | null | undefined): string {
  return `${Math.round((ratio ?? 0) * 100)}%`;
}

export function pluralize(count: number, singular: string, plural = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : plural}`;
}

/** "12.4 MB": a file's size in the units the backup's own detail line uses (1 KB = 1,024 bytes). */
export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let n = bytes / 1024;
  let unit = 0;
  while (n >= 1024 && unit < units.length - 1) {
    n /= 1024;
    unit += 1;
  }
  return `${n.toFixed(1)} ${units[unit]}`;
}

/** "12 min", "3h 05m", "2 days 4h": how long something lasted (an outage), to the minute. */
export function formatLasted(seconds: number): string {
  const minutes = Math.round(Math.max(0, seconds) / 60);
  if (minutes < 1) return "under a minute";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ${String(minutes % 60).padStart(2, "0")}m`;
  const days = Math.floor(hours / 24);
  return `${pluralize(days, "day")}${hours % 24 ? ` ${hours % 24}h` : ""}`;
}

const zoneFormatters = new Map<string, Intl.DateTimeFormat>();
function zoneFormatter(zone: string): Intl.DateTimeFormat {
  let f = zoneFormatters.get(zone);
  if (!f) {
    try {
      f = new Intl.DateTimeFormat("en-GB", { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "short" });
    } catch {
      f = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "short" });
    }
    zoneFormatters.set(zone, f);
  }
  return f;
}

/** An organisation's own clock: "22:14" and its zone's short name ("GST"), for a moment in UTC. */
export function clockIn(zone: string, at: Date | number): { time: string; zone: string } {
  const parts = zoneFormatter(zone).formatToParts(at);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return { time: `${get("hour")}:${get("minute")}`, zone: get("timeZoneName") };
}

/** Minutes past local midnight in `zone` (0–1439), for placing a moment on a 24-hour strip. */
export function minutesInZone(zone: string, at: Date | number): number {
  const { time } = clockIn(zone, at);
  const [h, m] = time.split(":").map(Number);
  return (h ?? 0) * 60 + (m ?? 0);
}

/** "09:00" → 540. */
export const minutesOf = (hhmm: string) => {
  const [h, m] = hhmm.split(":").map(Number);
  return (h ?? 0) * 60 + (m ?? 0);
};

const dayLineFormatters = new Map<string, Intl.DateTimeFormat>();
/** "Sat 24 Oct" in `zone`. */
export function dayLineIn(zone: string, at: Date | number): string {
  let f = dayLineFormatters.get(zone);
  if (!f) {
    try {
      f = new Intl.DateTimeFormat("en-GB", { timeZone: zone, weekday: "short", day: "numeric", month: "short" });
    } catch {
      f = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" });
    }
    dayLineFormatters.set(zone, f);
  }
  return f.format(at).replace(",", "");
}
