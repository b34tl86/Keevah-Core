// How reports write their figures. A report reads durations as m:ss, as the server's duration_text does; the
// dashboard keeps lib/format's "3m 07s".

/** "0:14", "3:42", "1:02:05"; "—" for none. Rounds to whole seconds. */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const ss = String(total % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

/** A chart series' colour, from the validated series tokens (both themes), in order and round again after eight. */
export const seriesColor = (index: number): string => `var(--series-${(index % 8) + 1})`;
