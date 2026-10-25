import type { ReactNode } from "react";

/** A heading in the board's voice: a plain title, an optional quiet note, and an optional way onward. */
export function SectionHead({ id, title, note, children }: { id: string; title: string; note?: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
      <div className="flex items-baseline gap-3">
        <h2 id={id} className="text-xl font-semibold tracking-[-0.01em]">
          {title}
        </h2>
        {note && <span className="text-sm text-muted-foreground tabular-nums">{note}</span>}
      </div>
      {children}
    </div>
  );
}
