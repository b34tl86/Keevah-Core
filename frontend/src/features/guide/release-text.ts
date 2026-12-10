// How much of a What's new change to show before Show more (WhatsNew.tsx).
import type { WhatsNewItem } from "./whats-new";

/** A change longer than this (title, text and details together) shows its first sentence until Show more. */
const LONG = 280;
/** The most of a change's text shown before Show more. */
const PREVIEW = 200;

export const isLong = (item: WhatsNewItem): boolean =>
  (item.title?.length ?? 0) + item.text.length + (item.details ?? []).join("").length > LONG;

/** A long change's opening: its first sentence when that is short enough, else as many whole words as fit, then "…". */
export function preview(text: string): string {
  const sentence = /^.*?[.!?](?=\s+["“(]?[A-Z0-9]|$)/s.exec(text)?.[0];
  if (sentence && sentence.length <= PREVIEW) return `${sentence} …`;
  const cut = text.slice(0, PREVIEW + 1);
  const words = /\s/.test(cut) ? cut.replace(/\s+\S*$/, "") : cut.slice(0, PREVIEW);
  return `${words.replace(/[\s,;:(–—-]+$/, "")}…`;
}
