import { useId } from "react";
import { RankedBars, type RankedItem } from "./RankedBars";
import { count } from "./figures";

/** The most rows shown: an organisation can list 200 people, so past this the quietest share one row. */
const MOST_ROWS = 10;

/** Calls the receptionist put through to a person asked for by name. Nothing at all when there were none. */
export function ByPerson({ people }: { people: Record<string, number> }) {
  const id = useId();
  const ranked = Object.entries(people)
    .filter(([, calls]) => calls > 0)
    .sort(([a, x], [b, y]) => y - x || a.localeCompare(b));
  if (!ranked.length) return null;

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
  return (
    <RankedBars
      id={`${id}-title`}
      title="Put through to people"
      items={items}
      total={total}
      note={`${count(total)} ${total === 1 ? "call" : "calls"}, by person`}
    />
  );
}
