import { useNow } from "@/hooks/use-now";
import type { KnowledgeSummary } from "@/types/api";
import { holdings, sentence, sinceText } from "./format";

/**
 * The page's one sentence: what the receptionist knows and answers from, and when it last changed. Its own
 * component so the clock that keeps "2 hours ago" true re-renders this line, not the page.
 */
export function SummaryLine({
  summary,
  name,
  organisation,
  ready,
}: {
  summary: KnowledgeSummary;
  name: string;
  organisation: string;
  /** Whether anything can be answered from yet (has_knowledge). */
  ready: boolean;
}) {
  const now = useNow();
  const held = holdings(summary);
  if (!held) {
    return `Nothing here yet. Upload a document, add a URL link or write a note, and ${name} can answer callers from it.`;
  }
  const since = sinceText(summary.last_change_at, now);
  return [
    `What ${name} knows about ${organisation} and answers callers from: ${held}.`,
    since ? `Last change ${since}.` : null,
    ready ? null : `${sentence(name)} can't answer from any of it until something has been read.`,
  ]
    .filter(Boolean)
    .join(" ");
}
