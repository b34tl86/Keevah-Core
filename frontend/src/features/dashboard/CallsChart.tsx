import { useId, useMemo, useState } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { useNow } from "@/hooks/use-now";
import { minutesInZone } from "@/lib/format";
import type { Stats } from "./api";
import { count } from "./figures";
import { chartScale } from "./scale";

const MAX_SERIES = 7; // more organisations than this: the smallest fold into "Other"
const W = 640;
const H = 200;
const LEFT = 30; // room for the axis labels; wider when the top label is long ("1,500")
const RIGHT = 8;
const TOP = 10;
const BOTTOM = 22;
const shortDay = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });

interface Series {
  key: string;
  name: string;
  color: string;
  ids: number[];
}

/** One series per organisation, coloured by its place in id order so it keeps its colour; beyond seven the
 * smallest (by calls in these dates) fold into "Other". */
function seriesFor(stats: Stats, organisations: { id: number; name: string }[]): Series[] {
  const byId = [...organisations].sort((a, b) => a.id - b.id);
  const toSeries = (list: typeof byId) =>
    list.map((o, i) => ({ key: String(o.id), name: o.name, color: `var(--series-${i + 1})`, ids: [o.id] }));
  if (byId.length <= MAX_SERIES) return toSeries(byId);
  const calls = new Map(stats.organisations.map((o) => [o.tenant_id, o.totals.calls]));
  const kept = new Set(
    [...byId].sort((a, b) => (calls.get(b.id) ?? 0) - (calls.get(a.id) ?? 0) || a.id - b.id).slice(0, MAX_SERIES).map((o) => o.id),
  );
  const other = byId.filter((o) => !kept.has(o.id)).map((o) => o.id);
  return [...toSeries(byId.filter((o) => kept.has(o.id))), { key: "other", name: "Other", color: "var(--series-8)", ids: other }];
}

function bucketName(label: string, hourly: boolean): string {
  if (hourly) return `${label}:00`;
  const [y, m, d] = label.split("-").map(Number);
  return shortDay.format(new Date(y!, m! - 1, d!));
}

/**
 * Calls per hour (one date) or per day (a range), stacked by organisation. Hover or focus a bar for its
 * counts; the same numbers are in a table, which can also be shown on screen. With two or more
 * organisations each legend entry hides or shows one; the colours stay put and the table keeps everyone.
 */
export function CallsChart({ stats, organisations, single, zone }: {
  stats: Stats;
  organisations: { id: number; name: string }[];
  single: boolean;
  /** The organisation's time zone, for the "now" marker in the one-organisation view. */
  zone?: string;
}) {
  const id = useId();
  const now = useNow();
  const [active, setActive] = useState<number | null>(null);
  const [showTable, setShowTable] = useState(false);
  /** Organisation ids taken off the chart from the legend. */
  const [hidden, setHidden] = useState<ReadonlySet<number>>(() => new Set());
  const hourly = stats.granularity === "hour";
  const series = useMemo(() => seriesFor(stats, organisations), [stats, organisations]);
  const stacked = series.length >= 2; // one organisation: no legend, nothing to hide
  const shown = series.map((s) => !stacked || !s.ids.every((i) => hidden.has(i)));
  const values = stats.buckets.map((b) => series.map((s) => s.ids.reduce((sum, i) => sum + (b.counts[String(i)] ?? 0), 0)));
  const totals = values.map((v) => v.reduce((a, b) => a + b, 0)); // everyone, for the table
  const drawn = values.map((v) => v.reduce((a, b, k) => a + (shown[k] ? b : 0), 0)); // the organisations shown
  // Whole numbers on an even 1, 2 or 5 step, so the axis never reads 0, 13, 25, 38, 50.
  const { top, ticks } = chartScale(Math.max(0, ...drawn));
  const left = Math.max(LEFT, 12 + 6.5 * count(top).length);
  const plotW = W - left - RIGHT;
  const plotH = H - TOP - BOTTOM;
  const slot = plotW / Math.max(1, stats.buckets.length);
  const barW = Math.min(28, slot * 0.62);
  const y = (v: number) => TOP + plotH - (v / top) * plotH;
  const stride = hourly ? 3 : Math.max(1, Math.ceil(stats.buckets.length / 8));
  const nowX = single && hourly && stats.includes_today && zone ? left + (minutesInZone(zone, now) / 60) * slot : null;
  const title = hourly ? "Calls per hour" : "Calls per day";
  const toggle = (s: Series, show: boolean) =>
    setHidden((before) => {
      const next = new Set(before);
      for (const i of s.ids) {
        if (show) next.delete(i);
        else next.add(i);
      }
      return next;
    });

  return (
    <section aria-labelledby={`${id}-title`} className="min-w-0 space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id={`${id}-title`} className="text-xl font-semibold tracking-[-0.01em]">
          {title}
        </h2>
        {stats.totals.calls > 0 && (
          <Button type="button" variant="ghost" size="sm" aria-expanded={showTable} onClick={() => setShowTable((s) => !s)}>
            {showTable ? "Hide the table" : "Show as a table"}
          </Button>
        )}
      </div>
      <div className="rounded-md border bg-card p-4">
        {stats.totals.calls === 0 ? (
          <p className="py-10 text-center text-sm text-muted-foreground">No calls in these dates.</p>
        ) : (
          <>
            {stacked && (
              <ul aria-label="Legend" className="mb-3 flex flex-wrap gap-2 text-xs">
                {series.map((s, k) => (
                  <li key={s.key}>
                    <button
                      type="button"
                      aria-pressed={shown[k]}
                      onClick={() => toggle(s, !shown[k])}
                      className={cn(
                        "inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 outline-none hover:bg-muted",
                        "focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50",
                        !shown[k] && "text-muted-foreground line-through",
                      )}
                    >
                      {/* Shown: a filled swatch. Hidden: its outline only, and the name struck through. */}
                      <span
                        aria-hidden="true"
                        className="size-2.5 rounded-[2px] border-2"
                        style={{ borderColor: s.color, background: shown[k] ? s.color : "transparent" }}
                      />
                      {s.name}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {shown.every((on) => !on) ? (
              <p className="py-10 text-center text-sm text-muted-foreground">
                Every organisation is hidden. Choose one above to show it.
              </p>
            ) : (
              <div className="relative">
                <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img"
                     aria-label={stacked ? `${title}, stacked by organisation` : title}>
                  {ticks.map((tick) => (
                    <g key={tick}>
                      <line x1={left} x2={W - RIGHT} y1={y(tick)} y2={y(tick)} className="stroke-border" strokeWidth={1} />
                      <text x={left - 6} y={y(tick) + 4} textAnchor="end" className="fill-muted-foreground text-[11px] tabular-nums">
                        {count(tick)}
                      </text>
                    </g>
                  ))}
                  {stats.buckets.map((bucket, i) => {
                    const x = left + i * slot + (slot - barW) / 2;
                    let base = TOP + plotH;
                    return (
                      <g key={bucket.index}>
                        {series.map((s, k) => {
                          const v = values[i]![k]!;
                          if (!v || !shown[k]) return null;
                          const h = (v / top) * plotH;
                          base -= h;
                          return <rect key={s.key} x={x} y={base + 1} width={barW} height={Math.max(h - 2, 1)} rx={2}
                                       style={{ fill: s.color }} />;
                        })}
                        {i % stride === 0 && (
                          <text x={x + barW / 2} y={H - 6} textAnchor="middle" className="fill-muted-foreground text-[11px] tabular-nums">
                            {hourly ? bucket.label : bucketName(bucket.label, false)}
                          </text>
                        )}
                        <rect
                          x={left + i * slot}
                          y={TOP}
                          width={slot}
                          height={plotH}
                          fill="transparent"
                          tabIndex={0}
                          aria-label={`${bucketName(bucket.label, hourly)}: ${count(drawn[i]!)} calls`}
                          className="outline-none focus-visible:stroke-ring"
                          onMouseEnter={() => setActive(i)}
                          onMouseLeave={() => setActive(null)}
                          onFocus={() => setActive(i)}
                          onBlur={() => setActive(null)}
                        />
                      </g>
                    );
                  })}
                  {nowX !== null && (
                    <g aria-hidden="true">
                      <line x1={nowX} x2={nowX} y1={TOP} y2={TOP + plotH} stroke="var(--wayfinding)" strokeWidth={2} />
                      <text x={nowX + 4} y={TOP + 10} className="fill-muted-foreground text-[11px]">now</text>
                    </g>
                  )}
                </svg>
                {active !== null && (
                  <div
                    role="tooltip"
                    className="pointer-events-none absolute top-0 z-10 -translate-x-1/2 rounded-md bg-foreground px-2.5 py-1.5 text-xs text-background shadow-md"
                    style={{ left: `${((left + active * slot + slot / 2) / W) * 100}%` }}
                  >
                    <p className="font-semibold">{bucketName(stats.buckets[active]!.label, hourly)}</p>
                    {series.map((s, k) =>
                      shown[k] && values[active]![k] ? (
                        <p key={s.key} className="tabular-nums">
                          {s.name}: {count(values[active]![k]!)}
                        </p>
                      ) : null,
                    )}
                    <p className="tabular-nums">Total: {count(drawn[active]!)}</p>
                  </div>
                )}
              </div>
            )}
          </>
        )}
        {/* A table can't shrink to sr-only's 1px, so a box of its own clips it: hidden, it can't push a phone's page
            sideways; shown, it scrolls inside the card when it is wider than the screen. */}
        <div className={showTable ? "mt-4 overflow-x-auto" : "sr-only"}>
          <table className={cn("text-sm", showTable && "w-full")}>
            <caption className="sr-only">{title}</caption>
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                <th scope="col" className="py-1 font-medium">{hourly ? "Hour" : "Day"}</th>
                {series.map((s) => (
                  <th key={s.key} scope="col" className="py-1 text-right font-medium">{s.name}</th>
                ))}
                <th scope="col" className="py-1 text-right font-medium">Total</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {stats.buckets.map((bucket, i) => (
                <tr key={bucket.index} className="border-t border-board-rule">
                  <th scope="row" className="py-1 text-left font-normal">{bucketName(bucket.label, hourly)}</th>
                  {series.map((s, k) => (
                    <td key={s.key} className="py-1 text-right">{count(values[i]![k]!)}</td>
                  ))}
                  <td className="py-1 text-right">{count(totals[i]!)}</td>
                </tr>
              ))}
              <tr className="border-t font-semibold">
                <th scope="row" className="py-1 text-left">Total</th>
                {series.map((s, k) => (
                  <td key={s.key} className="py-1 text-right">{count(values.reduce((sum, v) => sum + v[k]!, 0))}</td>
                ))}
                <td className="py-1 text-right">{count(stats.totals.calls)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
