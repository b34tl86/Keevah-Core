// A report table's cells as the screen writes them.
import { formatPercent, parseUtc } from "@/lib/format";
import { formatDuration } from "./format";
import type { Column, ColumnKind, DateFormat, DurationFormat, Formats } from "./types";

const NUMERIC: ReadonlySet<ColumnKind> = new Set(["int", "percent", "duration"]);

/** Numbers right-align. */
export const isNumeric = (kind: ColumnKind) => NUMERIC.has(kind);

const dateTimes = new Map<string, Intl.DateTimeFormat>();
function dateTimeIn(zone: string): Intl.DateTimeFormat {
  let format = dateTimes.get(zone);
  if (!format) {
    format = new Intl.DateTimeFormat("en-GB", {
      timeZone: zone, day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    });
    dateTimes.set(zone, format);
  }
  return format;
}

const partsFormats = new Map<string, Intl.DateTimeFormat>();
/** The local date and time's parts on `zone`'s clock, numbers padded: { day: "04", month: "11", year: "2026", … }. */
function partsIn(zone: string, at: Date): Record<string, string> {
  let format = partsFormats.get(zone);
  if (!format) {
    format = new Intl.DateTimeFormat("en-GB", {
      timeZone: zone, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    });
    partsFormats.set(zone, format);
  }
  return Object.fromEntries(format.formatToParts(at).map((part) => [part.type, part.value]));
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The server's DATE_FORMATS (exporters.py), with " HH:MM" for a date and time. */
const DATE_FORMATS: Record<DateFormat, (p: Record<string, string>) => string> = {
  "d mmm yyyy": (p) => `${Number(p.day)} ${MONTHS[Number(p.month) - 1]} ${p.year}`,
  "dd/mm/yyyy": (p) => `${p.day}/${p.month}/${p.year}`,
  "yyyy-mm-dd": (p) => `${p.year}-${p.month}-${p.day}`,
};

/** The server's DURATION_FORMATS: "m:ss" is the screen's own (h:mm:ss from an hour), "h:mm:ss" always has hours. */
const DURATION_FORMATS: Record<DurationFormat, (seconds: number) => string> = {
  "m:ss": formatDuration,
  "h:mm:ss": (seconds) => {
    const total = Math.max(0, Math.round(seconds));
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${Math.floor(total / 3600)}:${pad(Math.floor((total % 3600) / 60))}:${pad(total % 60)}`;
  },
  seconds: (seconds) => String(Math.round(seconds)),
};

/**
 * "1,234", "46%", "1:05", "24 Nov 2026, 14:05" (on `zone`'s clock), "Yes"; "—" for none. A custom report's `formats`
 * write dates and lengths as its downloads do ("24/11/2026 14:05", "0:03:42", "222"); without them, as above.
 */
export function formatCell(column: Column, value: unknown, zone: string, formats?: Formats | null): string {
  if (value === null || value === undefined) return "—";
  switch (column.kind) {
    case "int":
      return Number(value).toLocaleString("en-GB");
    case "percent":
      return formatPercent(Number(value));
    case "duration":
      return formats ? DURATION_FORMATS[formats.duration](Number(value)) : formatDuration(Number(value));
    case "datetime": {
      const at = parseUtc(String(value));
      if (!at) return "—";
      if (!formats) return dateTimeIn(zone).format(at);
      const parts = partsIn(zone, at);
      return `${DATE_FORMATS[formats.date](parts)} ${parts.hour}:${parts.minute}`;
    }
    case "bool":
      return value ? "Yes" : "No";
    default:
      return String(value);
  }
}
