import { useId } from "react";
import { CATCH_ALL_REASONS, callReasonLabel } from "@/lib/callReasons";
import { count } from "./figures";
import { RankedBars } from "./RankedBars";

/** Why people called, as the receptionist recorded it, busiest reason first. */
export function WhatCallersWanted({ intents }: { intents: Record<string, number> }) {
  const items = Object.entries(intents).map(([key, calls]) => ({
    key,
    label: callReasonLabel(key),
    count: calls,
    last: CATCH_ALL_REASONS.includes(key),
  }));
  // "Something else" before "No reason recorded", whichever had more calls.
  items.sort((a, b) => CATCH_ALL_REASONS.indexOf(a.key) - CATCH_ALL_REASONS.indexOf(b.key));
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
