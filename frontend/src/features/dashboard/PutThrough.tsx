import { useId, useRef, useState, type KeyboardEvent } from "react";
import { cn } from "@/lib/utils";
import { ByDepartment } from "./ByDepartment";
import { RankedList, type RankedItem } from "./RankedBars";
import { departmentRanking, NOBODY_TO_STAFF } from "./breakdowns";
import { count } from "./figures";

/** The most rows shown: an organisation can list 200 people, so past this the quietest share one row. */
const MOST_ROWS = 10;

/** Calls put through to a person asked for by name, as ranked rows, and their total. No rows when there were none. */
function personRanking(people: Record<string, number>): { items: RankedItem[]; total: number } {
  const ranked = Object.entries(people)
    .filter(([, calls]) => calls > 0)
    .sort(([a, x], [b, y]) => y - x || a.localeCompare(b));
  const total = ranked.reduce((sum, [, calls]) => sum + calls, 0);
  // Fold at least two, so the last row never stands for one person who could have had their own.
  const shown = ranked.length > MOST_ROWS ? ranked.slice(0, MOST_ROWS - 1) : ranked;
  const rest = ranked.slice(shown.length);
  // Names are as given: a person's name is never humanised.
  const items: RankedItem[] = shown.map(([name, calls]) => ({ key: name, label: name, count: calls }));
  if (rest.length) {
    // "#" can't start a name, so the key never meets a person's.
    const calls = rest.reduce((sum, [, n]) => sum + n, 0);
    items.push({ key: "#others", label: `${rest.length} other people`, count: calls, last: true });
  }
  return { items, total };
}

type Tab = "departments" | "people";

/**
 * Who calls were put through to, on two tabs: Put through to staff (by department) and Put through to people
 * (asked for by name). With nobody asked for by name it is the staff list alone, under its own title. It opens
 * on staff, or on people when no call went to a department.
 */
export function PutThrough({ departments, people }: { departments: Record<string, number>; people: Record<string, number> }) {
  const id = useId();
  const byDepartment = departmentRanking(departments);
  const byPerson = personRanking(people);
  const [chosen, setChosen] = useState<Tab>(byDepartment.total > 0 ? "departments" : "people");
  const buttons = useRef<Partial<Record<Tab, HTMLButtonElement | null>>>({});
  if (!byPerson.items.length) return <ByDepartment departments={departments} />;

  const tabs: Array<{ key: Tab; label: string; ranking: typeof byDepartment; empty?: string }> = [
    { key: "departments", label: "Put through to staff", ranking: byDepartment, empty: NOBODY_TO_STAFF },
    { key: "people", label: "Put through to people", ranking: byPerson },
  ];

  // Arrow keys move along the tabs and round, Home and End go to the ends; each choice shows its list at once.
  function onKeyDown(event: KeyboardEvent, index: number) {
    const last = tabs.length - 1;
    const moves: Record<string, number> = {
      ArrowRight: index === last ? 0 : index + 1,
      ArrowLeft: index === 0 ? last : index - 1,
      Home: 0,
      End: last,
    };
    const next = moves[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setChosen(tabs[next]!.key);
    buttons.current[tabs[next]!.key]?.focus();
  }

  return (
    <section aria-label="Put through" className="@container min-w-0 space-y-2">
      {/* The two titles are the tabs, on a hairline; the chosen one carries the yellow "you are here" bar. 32px tall
          from 640px, so with the 8px gap the card starts where its neighbours' cards do, under their titles. In a
          column narrower than 360px (a phone, or three across beside the sidebar) they step down a size to stay on
          one line. */}
      <div role="tablist" aria-label="Put through" className="flex gap-4 shadow-[inset_0_-1px_0_var(--border)] @min-[22.5rem]:gap-6">
        {tabs.map((tab, i) => {
          const on = tab.key === chosen;
          return (
            <button
              key={tab.key}
              ref={(button) => {
                buttons.current[tab.key] = button;
              }}
              id={`${id}-${tab.key}-tab`}
              type="button"
              role="tab"
              aria-selected={on}
              aria-controls={`${id}-${tab.key}`}
              tabIndex={on ? 0 : -1}
              onClick={() => setChosen(tab.key)}
              onKeyDown={(event) => onKeyDown(event, i)}
              className={cn(
                "min-h-11 min-w-0 pb-3 text-left text-sm font-semibold tracking-[-0.01em] transition-[color,box-shadow] sm:min-h-0",
                "@min-[22.5rem]:pb-2 @min-[22.5rem]:text-base",
                "rounded-t-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                on
                  ? "text-foreground shadow-[inset_0_-3px_0_var(--wayfinding)]"
                  : "text-muted-foreground hover:text-foreground hover:shadow-[inset_0_-3px_0_var(--border)]",
              )}
            >
              {tab.label}{" "}
              {/* Under 320px only screen readers get the count; the list under the tabs has it too. */}
              <span className="sr-only ml-0.5 text-xs font-normal text-muted-foreground tabular-nums @min-[20rem]:not-sr-only @min-[22.5rem]:ml-1 @min-[22.5rem]:text-sm">
                {count(tab.ranking.total)}
              </span>{" "}
              <span className="sr-only">{tab.ranking.total === 1 ? "call" : "calls"}</span>
            </button>
          );
        })}
      </div>
      {/* Both lists share one place, and the one not chosen keeps its room unseen (hidden from screen readers and
          the keyboard too), so the card is always the size of the longer list and nothing below moves. */}
      <div className="grid">
        {tabs.map((tab) => {
          const on = tab.key === chosen;
          return (
            <div
              key={tab.key}
              id={`${id}-${tab.key}`}
              role="tabpanel"
              aria-labelledby={`${id}-${tab.key}-tab`}
              // The lists hold nothing to focus, so the chosen panel itself is the next Tab stop after the tabs.
              tabIndex={on ? 0 : -1}
              style={on ? undefined : { visibility: "hidden" }}
              className="col-start-1 row-start-1 grid rounded-md focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
            >
              <RankedList items={tab.ranking.items} total={tab.ranking.total} empty={tab.empty} />
            </div>
          );
        })}
      </div>
    </section>
  );
}
