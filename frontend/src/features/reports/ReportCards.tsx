import { cn } from "cn";
import type { Card } from "./types";

const TONE: Record<Card["tone"], string> = {
  good: "text-tone-success-fg",
  bad: "text-tone-danger-fg",
  neutral: "text-muted-foreground",
};

/** The report's headline numbers, as the dashboard's tiles without a sparkline. Figures exactly as the server writes them. */
export function ReportCards({ cards }: { cards: Card[] }) {
  if (!cards.length) return null;
  return (
    <ul aria-label="Headline numbers" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      {cards.map((card) => (
        <li key={card.key} className="min-w-0 rounded-md border bg-card px-4 py-3">
          <p className="text-sm text-muted-foreground">{card.label}</p>
          <p className="mt-1 text-[1.75rem] leading-tight font-semibold tracking-[-0.02em] tabular-nums">{card.display}</p>
          {card.note && <p className={cn("mt-1 text-xs tabular-nums", TONE[card.tone])}>{card.note}</p>}
        </li>
      ))}
    </ul>
  );
}
