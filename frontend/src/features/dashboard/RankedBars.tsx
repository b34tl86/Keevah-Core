import type { ReactNode } from "react";
import { SectionHead } from "./SectionHead";
import { shares } from "./breakdowns";
import { count } from "./figures";

export interface RankedItem {
  key: string;
  label: string;
  count: number;
  /** A catch-all ("Something else"): listed after the ranked items, in the order given. */
  last?: boolean;
}

/**
 * One row of a bar list: a label, a bar to scale (`fraction` of the track) and its figures. Shared by the
 * ranked lists and How calls ended, so lists side by side line up column for column.
 */
export function BarRow({ label, fraction, children }: { label: ReactNode; fraction: number; children: ReactNode }) {
  return (
    <li className="grid grid-cols-[9.5rem_minmax(0,1fr)_4.5rem] items-center gap-3 text-sm">
      <span className="[overflow-wrap:anywhere]">{label}</span>
      <span aria-hidden="true" className="h-2.5 rounded-[2px] bg-muted">
        <span className="block h-full rounded-[2px] bg-muted-foreground/70" style={{ width: `${fraction * 100}%` }} />
      </span>
      <span className="text-right tabular-nums">{children}</span>
    </li>
  );
}

/** Whether a ranking has anything to show: some calls, in at least one row. */
const hasRows = (items: RankedItem[], total: number) => total > 0 && items.some((item) => item.count > 0);

/**
 * A list ranked by count, busiest first: each row a label, a bar to scale against the busiest, its count
 * and its share of `total`. Rows with no calls are left out.
 */
export function RankedBars({ title, id, items, total, note, empty = "No calls in these dates." }: {
  title: string;
  /** The heading's id, which names the section. */
  id: string;
  items: RankedItem[];
  total: number;
  note?: string;
  /** What to say when there is nothing to rank. */
  empty?: string;
}) {
  return (
    <section aria-labelledby={id} className="min-w-0 space-y-3">
      <SectionHead id={id} title={title} note={hasRows(items, total) ? note : undefined} />
      <RankedList items={items} total={total} empty={empty} />
    </section>
  );
}

/** The card of a ranked list without a heading of its own, or what to say when there is nothing to rank. */
export function RankedList({ items, total, empty = "No calls in these dates." }: {
  items: RankedItem[];
  total: number;
  empty?: string;
}) {
  const counted = items.filter((item) => item.count > 0);
  const ranked = [
    ...counted.filter((item) => !item.last).sort((a, b) => b.count - a.count || a.label.localeCompare(b.label)),
    ...counted.filter((item) => item.last),
  ];
  const most = Math.max(1, ...ranked.map((item) => item.count));
  const percentages = shares(ranked.map((item) => item.count), total);

  return hasRows(items, total) ? (
    <ol className="space-y-2.5 rounded-md border bg-card p-4">
      {ranked.map((item, i) => (
        <BarRow key={item.key} label={item.label} fraction={item.count / most}>
          <span className="font-semibold">{count(item.count)}</span>{" "}
          <span className="text-muted-foreground">{percentages[i]! > 0 ? `${percentages[i]}%` : "<1%"}</span>
        </BarRow>
      ))}
    </ol>
  ) : (
    <p className="rounded-md border bg-card px-4 py-10 text-center text-sm text-muted-foreground">{empty}</p>
  );
}
