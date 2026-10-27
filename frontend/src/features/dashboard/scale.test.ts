import { chartScale } from "./scale";

describe("chartScale", () => {
  it.each([50, 37, 3, 0, 1250, 1, 2, 4, 6, 11, 99, 101])("max %i: whole, evenly spaced ticks on a 1-2-5 step", (max) => {
    const { top, ticks } = chartScale(max);
    expect(ticks.length).toBeGreaterThanOrEqual(3);
    expect(ticks.length).toBeLessThanOrEqual(6);
    expect(ticks[0]).toBe(0);
    expect(ticks.at(-1)).toBe(top);
    expect(top).toBeGreaterThanOrEqual(max);
    for (const tick of ticks) expect(Number.isInteger(tick)).toBe(true);
    const step = ticks[1]! - ticks[0]!;
    ticks.forEach((tick, i) => expect(tick).toBe(i * step));
    const power = 10 ** Math.floor(Math.log10(step));
    expect([1, 2, 5]).toContain(step / power);
  });

  it("50 gives 0 to 50 in tens", () => {
    expect(chartScale(50).ticks).toEqual([0, 10, 20, 30, 40, 50]);
  });

  it("small and large counts", () => {
    expect(chartScale(37).ticks).toEqual([0, 10, 20, 30, 40]);
    expect(chartScale(3).ticks).toEqual([0, 1, 2, 3]);
    expect(chartScale(0).ticks).toEqual([0, 1, 2]);
    expect(chartScale(1250).ticks).toEqual([0, 500, 1000, 1500]);
  });
});
