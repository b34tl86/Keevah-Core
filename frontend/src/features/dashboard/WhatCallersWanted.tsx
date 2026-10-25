import { useId } from "react";
import { RankedBars } from "./RankedBars";
import { CATCH_ALL_INTENTS, intentLabel } from "./breakdowns";
import { count } from "./figures";

/** Why people called, as the receptionist recorded it, busiest reason first. */
export function WhatCallersWanted({ intents }: { intents: Record<string, number> }) {
  const items = Object.entries(intents).map(([key, calls]) => ({
    key,
    label: intentLabel(key),
    count: calls,
    last: CATCH_ALL_INTENTS.includes(key),
  }));
  // "Something else" before "No reason recorded", whichever had more calls.
  items.sort((a, b) => CATCH_ALL_INTENTS.indexOf(a.key) - CATCH_ALL_INTENTS.indexOf(b.key));
  const id = useId();
  const total = items.reduce((sum, item) => sum + item.count, 0);
  return (
    <RankedBars
      id={`${id}-title`}
      title="What callers wanted"
      items={items}
      total={total}
      note={`${count(total)} ${total === 1 ? "call" : "calls"}`}
    />
  );
}
