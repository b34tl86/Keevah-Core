// The calls chart's y axis.

/** At most this many steps up the axis (six ticks, counting 0). */
const MAX_STEPS = 5;

/**
 * Ticks for an axis from 0 that reaches `max`: whole numbers, evenly spaced on a 1, 2 or 5 × 10ⁿ step, 3 to 6 of
 * them, the top one at or above `max`. 50 -> 0, 10, 20, 30, 40, 50; 3 -> 0, 1, 2, 3; 0 -> 0, 1, 2.
 */
export function chartScale(max: number): { top: number; ticks: number[] } {
  const most = Number.isFinite(max) ? Math.max(0, Math.ceil(max)) : 0;
  for (let power = 1; ; power *= 10) {
    for (const m of [1, 2, 5]) {
      const step = m * power;
      const steps = Math.max(2, Math.ceil(most / step));
      if (steps <= MAX_STEPS) return { top: steps * step, ticks: Array.from({ length: steps + 1 }, (_, i) => i * step) };
    }
  }
}
