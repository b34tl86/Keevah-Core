import { describe, expect, it } from "vitest";
import { describePeriod, readPeriod } from "./period";

const TODAY = new Date(2026, 9, 24, 12); // 24 October 2026, local time

describe("readPeriod", () => {
  it("reads a quick range", () => {
    expect(readPeriod(new URLSearchParams("range=7d"))).toEqual({ range: "7d" });
  });

  it("reads chosen dates", () => {
    expect(readPeriod(new URLSearchParams("from=2026-10-01&to=2026-10-24"))).toEqual({
      from: "2026-10-01",
      to: "2026-10-24",
    });
  });

  it.each(["from=2026-10-24&to=2026-10-01", "range=week", "", "from=2026-10-01", "from=x&to=y", "from=2026-02-31&to=2026-03-01"])(
    "falls back to today for %j",
    (query) => {
      expect(readPeriod(new URLSearchParams(query))).toEqual({ range: "today" });
    },
  );
});

describe("describePeriod", () => {
  it.each([
    [{ range: "today" as const }, "Today"],
    [{ range: "yesterday" as const }, "Yesterday"],
    [{ range: "7d" as const }, "Last 7 days"],
    [{ range: "30d" as const }, "Last 30 days"],
    [{ from: "2026-10-01", to: "2026-10-24" }, "1 Oct – 24 Oct 2026"],
    [{ from: "2026-10-22", to: "2026-10-22" }, "22 Oct 2026"],
    [{ from: "2025-12-20", to: "2026-01-05" }, "20 Dec 2025 – 5 Jan 2026"],
  ])("describes %j", (period, text) => {
    expect(describePeriod(period, TODAY)).toBe(text);
  });
});
