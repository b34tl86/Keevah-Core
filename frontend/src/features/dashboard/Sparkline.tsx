const WIDTH = 96;
const HEIGHT = 28;
/** Room for the end dot, so it isn't clipped at the edges. */
const INSET = 2.5;

const tenth = (n: number) => Math.round(n * 10) / 10;

/**
 * A quiet trend line: one point per value, scaled from zero to the largest, the latest point marked. It sits
 * beside a figure that says the same in words, so assistive technology skips it; `label` names the series for
 * a pointer's tooltip ("Calls received, by day"). Nothing is drawn for fewer than two values.
 */
export function Sparkline({ values, label }: { values: number[]; label: string }) {
  if (values.length < 2) return null;
  const safe = values.map((v) => (Number.isFinite(v) ? Math.max(0, v) : 0));
  const top = Math.max(...safe);
  const x = (i: number) => INSET + (i * (WIDTH - 2 * INSET)) / (safe.length - 1);
  const y = (v: number) => HEIGHT - INSET - (top > 0 ? (v / top) * (HEIGHT - 2 * INSET) : 0);
  const last = safe.length - 1;
  return (
    <svg aria-hidden="true" width={WIDTH} height={HEIGHT} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="block shrink-0">
      <title>{label}</title>
      <polyline
        points={safe.map((v, i) => `${tenth(x(i))},${tenth(y(v))}`).join(" ")}
        fill="none"
        strokeWidth={1.5}
        strokeLinecap="round"
        strokeLinejoin="round"
        className="stroke-muted-foreground"
      />
      <circle cx={tenth(x(last))} cy={tenth(y(safe[last]!))} r={2} className="fill-foreground" />
    </svg>
  );
}
