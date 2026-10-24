// The one place values are formatted for display. Mirrors the old server-rendered dashboard's filters.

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

const dateTimeFmt = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
const timeFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", hour: "2-digit", minute: "2-digit", hour12: false });
const dateFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", year: "numeric", month: "short", day: "2-digit" });

/** "23 Oct 2026, 10:05" (UTC). */
export function formatDateTime(value: string | null | undefined): string {
  const date = parseUtc(value);
  return date ? dateTimeFmt.format(date) : "—";
}

export function formatTime(value: string | null | undefined): string {
  const date = parseUtc(value);
  return date ? timeFmt.format(date) : "—";
}

/**
 * Format time in the user's browser/local timezone (e.g. "14:05").
 */
export function formatLocalTime(value: string | null | undefined): string {
  const date = parseUtc(value);
  if (!date) return "—";
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

/**
 * Short timezone identifier or abbreviation for the local environment (e.g. "EDT", "GMT+4").
 */
export function getLocalTimeZone(): string {
  try {
    const parts = new Intl.DateTimeFormat(undefined, { timeZoneName: "short" }).formatToParts(new Date());
    const tzPart = parts.find((p) => p.type === "timeZoneName");
    return tzPart?.value || "Local";
  } catch {
    return "Local";
  }
}

export function formatDate(value: string | null | undefined): string {
  const date = parseUtc(value);
  return date ? dateFmt.format(date) : "—";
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
