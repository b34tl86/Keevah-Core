// A report table's cells as the screen writes them.
import { formatPercent, parseUtc } from "@/lib/format";
import { formatDuration } from "./format";
import type { Column, ColumnKind } from "./types";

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

/** "1,234", "46%", "1:05", "24 Nov 2026, 14:05" (on `zone`'s clock), "Yes"; "—" for none. */
export function formatCell(column: Column, value: unknown, zone: string): string {
  if (value === null || value === undefined) return "—";
  switch (column.kind) {
    case "int":
      return Number(value).toLocaleString("en-GB");
    case "percent":
      return formatPercent(Number(value));
    case "duration":
      return formatDuration(Number(value));
    case "datetime": {
      const at = parseUtc(String(value));
      return at ? dateTimeIn(zone).format(at) : "—";
    }
    case "bool":
      return value ? "Yes" : "No";
    default:
      return String(value);
  }
}
