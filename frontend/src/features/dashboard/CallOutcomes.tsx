import type { Outcomes } from "./api";
import { BarRow } from "./RankedBars";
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
          <BarRow key={key} label={label} fraction={outcomes[key] / most}>
            <span className="font-semibold">{count(outcomes[key])}</span>
          </BarRow>
        ))}
      </ul>
    </section>
  );
}
