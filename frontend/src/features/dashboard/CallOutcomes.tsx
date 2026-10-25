import type { Outcomes } from "./api";
import { count } from "./figures";

const OUTCOMES: { key: keyof Outcomes; label: string }[] = [
  { key: "completed", label: "Answered and done" },
  { key: "transferred", label: "Put through to staff" },
  { key: "voicemail", label: "Message taken" },
  { key: "abandoned", label: "Hung up early" },
];

/** How the calls in the chosen dates ended. */
export function CallOutcomes({ outcomes }: { outcomes: Outcomes }) {
  const most = Math.max(1, ...OUTCOMES.map((o) => outcomes[o.key]));
  return (
    <section aria-labelledby="outcomes-title" className="space-y-3">
      <h2 id="outcomes-title" className="text-xl font-semibold tracking-[-0.01em]">
        How calls ended
      </h2>
      <ul className="space-y-2.5 rounded-md border bg-card p-4">
        {OUTCOMES.map(({ key, label }) => (
          <li key={key} className="grid grid-cols-[9.5rem_minmax(0,1fr)_3rem] items-center gap-3 text-sm">
            <span>{label}</span>
            <span aria-hidden="true" className="h-2.5 rounded-[2px] bg-muted">
              <span
                className="block h-full rounded-[2px] bg-muted-foreground/70"
                style={{ width: `${(outcomes[key] / most) * 100}%` }}
              />
            </span>
            <span className="text-right font-semibold tabular-nums">{count(outcomes[key])}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
