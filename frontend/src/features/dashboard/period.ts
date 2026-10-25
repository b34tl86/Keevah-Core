// The dashboard's dates, kept in the page address: quick choices as words (a bookmark of "today" stays
// today), chosen dates as YYYY-MM-DD. Matches backend/services/dashboard_stats.py.
import { useCallback } from "react";
import { useSearchParams } from "react-router";
import { minutesInZone } from "@/lib/format";

export const PRESETS = ["today", "yesterday", "7d", "30d"] as const;
export type Preset = (typeof PRESETS)[number];
export type PeriodParams = { range: Preset } | { from: string; to: string };

export const MAX_DAYS = 366;
const TODAY: PeriodParams = { range: "today" };
const PRESET_LABELS: Record<Preset, string> = {
  today: "Today",
  yesterday: "Yesterday",
  "7d": "Last 7 days",
  "30d": "Last 30 days",
};
const DAY_MS = 86_400_000;

/** "2026-10-24" -> that local date; null unless it's a real calendar date. */
export function parseIsoDate(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  const date = new Date(year, month - 1, day);
  return date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day ? date : null;
}

export function isoDate(date: Date): string {
  const mm = String(date.getMonth() + 1).padStart(2, "0");
  const dd = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${mm}-${dd}`;
}

export function startOfDay(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

export function daysBetween(from: Date, to: Date): number {
  return Math.round((startOfDay(to).getTime() - startOfDay(from).getTime()) / DAY_MS) + 1;
}

export const isPreset = (p: PeriodParams): p is { range: Preset } => "range" in p;

/**
 * The current local hour on these clocks: the latest among `zones`, each organisation being on its own;
 * null with none. Today's numbers stop here, since the hours after it haven't happened.
 */
export function latestHour(zones: string[], now: number): number | null {
  if (!zones.length) return null;
  return Math.max(...zones.map((zone) => Math.floor(minutesInZone(zone, now) / 60)));
}

/** What the address asks for; anything the API would refuse falls back to today. */
export function readPeriod(params: URLSearchParams, today: Date = new Date()): PeriodParams {
  const range = params.get("range");
  if (range !== null) return (PRESETS as readonly string[]).includes(range) ? { range: range as Preset } : TODAY;
  const from = params.get("from");
  const to = params.get("to");
  const start = from ? parseIsoDate(from) : null;
  const end = to ? parseIsoDate(to) : null;
  if (!start || !end || end < start || end > startOfDay(today) || daysBetween(start, end) > MAX_DAYS) return TODAY;
  return { from: from!, to: to! };
}

const dayMonth = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
const dayMonthYear = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });

/** "Today", "Last 7 days", "1 Oct – 24 Oct 2026", "22 Oct 2026". */
export function describePeriod(period: PeriodParams, _today: Date = new Date()): string {
  if (isPreset(period)) return PRESET_LABELS[period.range];
  const from = parseIsoDate(period.from);
  const to = parseIsoDate(period.to);
  if (!from || !to) return PRESET_LABELS.today;
  if (period.from === period.to) return dayMonthYear.format(from);
  const first = from.getFullYear() === to.getFullYear() ? dayMonth.format(from) : dayMonthYear.format(from);
  return `${first} – ${dayMonthYear.format(to)}`;
}

/** The period in the address, and a setter that keeps every other search parameter. */
export function usePeriod(): [PeriodParams, (period: PeriodParams) => void] {
  const [params, setParams] = useSearchParams();
  const period = readPeriod(params);
  const setPeriod = useCallback(
    (next: PeriodParams) => {
      setParams((current) => {
        const updated = new URLSearchParams(current);
        for (const key of ["range", "from", "to"]) updated.delete(key);
        if (isPreset(next)) updated.set("range", next.range);
        else {
          updated.set("from", next.from);
          updated.set("to", next.to);
        }
        return updated;
      });
    },
    [setParams],
  );
  return [period, setPeriod];
}
