import { useId, useLayoutEffect, useState, type PointerEvent } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { SectionHead } from "@/features/dashboard/SectionHead";
import { chartScale } from "@/features/dashboard/scale";
import { seriesColor } from "./format";
import type { LineChart as LineChartData } from "./types";

/** The drawing's width until its box is measured (and in print). On screen it is the box's own, so text is true size. */
const DEFAULT_W = 640;
/** Narrower than this the picture scales down rather than drawing a plot too short to read. */
const MIN_W = 240;
const H = 200;
const RIGHT = 12;
const TOP = 10;
const BOTTOM = 22;
/** At most this many labels along the bottom, evenly spaced, as the PDF's chart has; fewer when they are long. */
const MAX_LABELS = 12;
/** A label's width in the viewBox, from its length: 11px text, a little wider than the average glyph. */
const CHAR_W = 6.5;
/** The least room between two labels. */
const LABEL_GAP = 12;
/** With more points than this the dots crowd the line: only the one under the pointer is drawn. */
const MAX_DOTS = 40;

const count = (n: number) => n.toLocaleString("en-GB");

/** The box's width in px, measured again whenever it changes; 0 until it is laid out. */
function useWidth(box: HTMLElement | null): number {
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    if (!box) return;
    const measure = () => setWidth(box.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    return () => observer.disconnect();
  }, [box]);
  return width;
}

/**
 * A custom report's calls per group as one line, in the first series' colour, on a 1-2-5 axis from 0. Hand-drawn SVG,
 * as the dashboard's chart is. The pointer names the nearest point; the same numbers as a table are the way through
 * by keyboard and screen reader (as StackedBarsChart does). `groupName` heads the table's first column ("Day").
 */
export function LineChart({ chart, groupName, className }: { chart: LineChartData; groupName: string; className?: string }) {
  const id = useId();
  const [showTable, setShowTable] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const [box, setBox] = useState<HTMLDivElement | null>(null);
  // One unit of the drawing is one px on screen, so the 11px labels read at 11px on a phone too (not 640 scaled down).
  const measured = useWidth(box);
  const W = measured > 0 ? Math.max(MIN_W, measured) : DEFAULT_W;
  const { points } = chart;
  if (!points.length) {
    return (
      <section aria-labelledby={`${id}-title`} className={cn("min-w-0 space-y-3 break-inside-avoid", className)}>
        <SectionHead id={`${id}-title`} title={chart.title} />
        <div className="rounded-md border bg-card p-4">
          <p className="py-10 text-center text-sm text-muted-foreground">No calls in these dates.</p>
        </div>
      </section>
    );
  }
  const { top, ticks } = chartScale(Math.max(0, ...points.map((p) => p.value)));
  const left = Math.max(30, 12 + 6.5 * count(top).length);
  // Labels are centred under their points, so the line starts and ends half the longest label in from the edges:
  // "19 Nov 2026" or "Week of 16 Nov 2026" stays inside the picture.
  const labelW = Math.min(W * 0.6, CHAR_W * Math.max(...points.map((p) => p.label.length)));
  const start = Math.max(left, labelW / 2);
  const plotW = W - start - Math.max(RIGHT, labelW / 2);
  const plotH = H - TOP - BOTTOM;
  const x = (i: number) => start + (points.length === 1 ? plotW / 2 : (i / (points.length - 1)) * plotW);
  const y = (v: number) => TOP + plotH - (v / top) * plotH;
  // As many labels as fit side by side, at most MAX_LABELS: every stride-th point, so two drawn labels are always at
  // least a label and a gap apart.
  const fits = Math.min(MAX_LABELS, Math.max(1, Math.floor(plotW / (labelW + LABEL_GAP)) + 1));
  const stride = fits <= 1 || points.length <= 1 ? points.length : Math.ceil((points.length - 1) / (fits - 1));
  const nearest = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width) return;
    const at = ((event.clientX - box.left) / box.width) * W;
    const i = points.length === 1 ? 0 : Math.round(((at - start) / plotW) * (points.length - 1));
    setActive(Math.min(points.length - 1, Math.max(0, i)));
  };
  const point = active === null ? undefined : points[active];

  return (
    <section aria-labelledby={`${id}-title`} className={cn("min-w-0 space-y-3 break-inside-avoid", className)}>
      <SectionHead id={`${id}-title`} title={chart.title}>
        <Button type="button" variant="ghost" size="sm" className="ml-auto print:hidden" aria-expanded={showTable}
                onClick={() => setShowTable((s) => !s)}>
          {showTable ? "Hide the table" : "Show as a table"}
        </Button>
      </SectionHead>
      <div className="space-y-4 rounded-md border bg-card p-4">
        <div ref={setBox} className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full touch-pan-y" role="img" aria-label={chart.title}
               onPointerMove={nearest} onPointerDown={nearest} onPointerLeave={() => setActive(null)}>
            {ticks.map((tick) => (
              <g key={tick}>
                <line x1={left} x2={W - RIGHT} y1={y(tick)} y2={y(tick)} className="stroke-border" strokeWidth={1} />
                <text x={left - 6} y={y(tick) + 4} textAnchor="end" className="fill-muted-foreground text-[11px] tabular-nums">
                  {count(tick)}
                </text>
              </g>
            ))}
            {points.map((p, i) =>
              i % stride === 0 ? (
                <text key={i} x={x(i)} y={H - 6} textAnchor="middle" className="fill-muted-foreground text-[11px] tabular-nums">
                  {p.label}
                </text>
              ) : null,
            )}
            <polyline
              points={points.map((p, i) => `${x(i)},${y(p.value)}`).join(" ")}
              fill="none"
              stroke={seriesColor(0)}
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
            {points.length <= MAX_DOTS && points.map((p, i) => (
              <circle key={i} cx={x(i)} cy={y(p.value)} r={3} fill={seriesColor(0)} />
            ))}
            {point && active !== null && (
              <g aria-hidden="true">
                <line x1={x(active)} x2={x(active)} y1={TOP} y2={TOP + plotH} className="stroke-border" strokeWidth={1} />
                <circle cx={x(active)} cy={y(point.value)} r={5} fill={seriesColor(0)} className="stroke-card" strokeWidth={2} />
              </g>
            )}
          </svg>
          {point && active !== null && (
            <div
              role="tooltip"
              className="pointer-events-none absolute top-0 z-10 -translate-x-1/2 rounded-md bg-foreground px-2.5 py-1.5 text-xs text-background shadow-md"
              style={{ left: `${(x(active) / W) * 100}%` }}
            >
              <p className="tabular-nums">{`${point.label}: ${count(point.value)} ${point.value === 1 ? "call" : "calls"}`}</p>
            </div>
          )}
        </div>
        {/* A table can't shrink to sr-only's 1px, so a box of its own clips it (as CallsChart's is). */}
        <div className={showTable ? "overflow-x-auto" : "sr-only"}>
          <Table aria-label={chart.title} className={cn("text-sm", showTable && "w-full")}>
            <TableHeader>
              <TableRow>
                <TableHead scope="col" className="px-2">{groupName}</TableHead>
                <TableHead scope="col" className="px-2 text-right">Calls</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody className="tabular-nums">
              {points.map((p, i) => (
                <TableRow key={i}>
                  <th scope="row" className="px-2 py-1 text-left font-normal">{p.label}</th>
                  <TableCell className="px-2 py-1 text-right">{count(p.value)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </div>
    </section>
  );
}
