// How the dashboard reads its breakdowns: the busiest times as shades and a sentence, what callers wanted
// and where they were put through as labelled shares.
import { humanize } from "@/lib/format";
import { daysBetween, parseIsoDate } from "./period";
import { oneDecimal } from "./figures";
import type { RankedItem } from "./RankedBars";

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

/**
 * Calls an hour by weekday (Monday first) and hour. Null where there is nothing to average: a whole row for a
 * weekday the dates don't include, or today's hours still to come when today is the only such weekday.
 */
export type WeekGrid = (number | null)[][];

/** How many times each weekday (Monday first) falls in `firstDay`..`lastDay`, both YYYY-MM-DD, inclusive. */
export function weekdaysIn(firstDay: string, lastDay: string): number[] {
  const times = Array<number>(7).fill(0);
  const first = parseIsoDate(firstDay); // a local calendar date, so its weekday is the one written
  const last = parseIsoDate(lastDay);
  if (!first || !last || last < first) return times;
  const monday = (first.getDay() + 6) % 7;
  for (let i = 0; i < daysBetween(first, last); i++) {
    const day = (monday + i) % 7;
    times[day] = times[day]! + 1;
  }
  return times;
}

/**
 * The API adds calls up across every Tuesday (say) in the dates, so a weekday that falls five times in a
 * month would look busier than one that falls four times. Divide each weekday by the times it falls, for
 * calls an hour on an average such day; a weekday that isn't in the dates becomes a row of nulls.
 *
 * When the dates end today, `hourNow` is the current local hour (`latestHour`). Today's hours up to it count
 * as having happened; the ones after it haven't, so they average over the other times today's weekday falls,
 * and are null (not yet) when it falls only today.
 */
export function averageByWeekday(
  grid: number[][], firstDay: string, lastDay: string, hourNow: number | null = null,
): WeekGrid {
  if (grid.length === 0) return [];
  const times = weekdaysIn(firstDay, lastDay);
  const last = parseIsoDate(lastDay);
  const today = hourNow === null || !last ? null : (last.getDay() + 6) % 7;
  return WEEKDAYS.map((_, day) => {
    const row = grid[day] ?? [];
    return Array.from({ length: 24 }, (_, h) => {
      const over = times[day]! - (day === today && h > hourNow! ? 1 : 0);
      return over > 0 ? (row[h] ?? 0) / over : null;
    });
  });
}

/** The heat shades, none to busiest, as whole class names so Tailwind finds them. Index them with heatStep. */
export const HEAT_SHADES = ["bg-heat-0", "bg-heat-1", "bg-heat-2", "bg-heat-3", "bg-heat-4", "bg-heat-5"] as const;

/** The shade (0 to 5) for an hour's calls: 0 is none; 1 to 5 split the busiest hour in fifths. */
export function heatStep(calls: number, busiest: number): number {
  if (calls <= 0 || busiest <= 0) return 0;
  // Averages are fractions: allow for rounding, so exactly four fifths stays in the fourth shade.
  return Math.min(5, Math.max(1, Math.ceil((5 * calls) / busiest - 1e-9)));
}

export const busiestIn = (grid: WeekGrid) => Math.max(0, ...grid.flat().map((calls) => calls ?? 0));

const hour = (h: number) => `${String(h).padStart(2, "0")}:00`;

/** [start, end) runs of consecutive hours: [10, 11, 14] -> [[10, 12], [14, 15]]. */
function runs(hours: number[]): [number, number][] {
  const out: [number, number][] = [];
  for (const h of hours) {
    const last = out.at(-1);
    if (last && last[1] === h) last[1] = h + 1;
    else out.push([h, h + 1]);
  }
  return out;
}

function days(list: number[]): string {
  if (list.length === 7) return "every day";
  const names = list.map((d) => `${WEEKDAYS[d]}s`);
  return names.length === 1 ? names[0]! : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/** "Tuesdays and Thursdays, 10:00–12:00" for each set of weekdays sharing the same hours; null if too many. */
function phrases(grid: WeekGrid, keep: (calls: number) => boolean): string[] | null {
  const groups = new Map<string, number[]>();
  for (const [day, row] of grid.entries()) {
    const busy = runs(row.flatMap((calls, h) => (calls !== null && keep(calls) ? [h] : [])));
    if (busy.length > 2) return null; // too scattered to say in one sentence
    if (busy.length === 0) continue;
    const key = busy.map(([a, b]) => `${hour(a)}–${hour(b)}`).join(" and ");
    groups.set(key, [...(groups.get(key) ?? []), day]);
  }
  return groups.size > 3 ? null : [...groups].map(([hours, list]) => `${days(list)}, ${hours}`);
}

/**
 * One sentence for the averaged weekday x hour grid (Monday first): the hours in the darkest shade, grouped by
 * weekday. "Busiest: Tuesdays and Thursdays, 10:00–12:00." When those are too scattered to say in a
 * sentence it names only the hours with the most calls, and failing that says the calls were spread out.
 */
export function busiestSentence(grid: WeekGrid): string {
  const busiest = busiestIn(grid);
  if (busiest === 0) return "No calls in these dates.";
  const parts =
    phrases(grid, (calls) => heatStep(calls, busiest) === 5) ?? phrases(grid, (calls) => calls === busiest);
  if (!parts) {
    return `Calls were spread out: no hour of the week averaged more than ${oneDecimal(busiest)} calls.`;
  }
  return `Busiest: ${parts.join("; ")}.`;
}

/** A department name as words ("customer_care" -> "Customer care"); an unmapped "ext 1999" as given. */
export const departmentLabel = (key: string) => (/^ext \S+$/.test(key) ? key : humanize(key));

export const NOBODY_TO_STAFF = "Nobody was put through to staff in these dates.";

/** Calls put through to staff as ranked rows, one per department, and their total. */
export function departmentRanking(departments: Record<string, number>): { items: RankedItem[]; total: number } {
  const items = Object.entries(departments).map(([key, calls]) => ({ key, label: departmentLabel(key), count: calls }));
  return { items, total: items.reduce((sum, item) => sum + item.count, 0) };
}

/**
 * Whole-number percentages of `total` that add up as the exact shares do (largest remainder), so a list
 * of every call reads 100% rather than 99% or 101%.
 */
export function shares(counts: number[], total: number): number[] {
  if (total <= 0) return counts.map(() => 0);
  const exact = counts.map((n) => (100 * n) / total);
  const out = exact.map((x) => Math.floor(x));
  let left = Math.round(exact.reduce((a, b) => a + b, 0)) - out.reduce((a, b) => a + b, 0);
  const order = exact.map((x, i) => [x - Math.floor(x), i] as const).sort((a, b) => b[0] - a[0] || a[1] - b[1]);
  for (const [, i] of order) {
    if (left <= 0) break;
    out[i] = out[i]! + 1;
    left -= 1;
  }
  return out;
}
