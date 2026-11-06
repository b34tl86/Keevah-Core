import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { BoardRow } from "@/features/board/api";
import { renderPage } from "@/test/render";
import { AlertStrip } from "./AlertStrip";
import type { Bucket, OrgStats, Stats, StatusItem, StatusPanel, Totals } from "./api";
import { averageByWeekday, busiestSentence, weekdaysIn } from "./breakdowns";
import { BusiestTimes } from "./BusiestTimes";
import { ByDepartment } from "./ByDepartment";
import { ByPerson } from "./ByPerson";
import { ByOrganisation } from "./ByOrganisation";
import { CallOutcomes } from "./CallOutcomes";
import { CallsChart } from "./CallsChart";
import { HeadlineNumbers } from "./HeadlineNumbers";
import { ServerStatusPanel } from "./ServerStatusPanel";
import { StatusPill } from "./StatusPill";
import { WhatCallersWanted } from "./WhatCallersWanted";

const totals = (calls: number, seconds = calls * 60): Totals => ({
  calls,
  handled: calls,
  abandoned: 0,
  seconds,
  average_seconds: calls ? Math.round(seconds / calls) : 0,
});

/** One chart bucket; every call handled, a minute each. */
const bucket = (index: number, label: string, counts: Record<string, number>): Bucket => {
  const calls = Object.values(counts).reduce((sum, n) => sum + n, 0);
  return { index, label, counts, handled: calls, abandoned: 0, seconds: calls * 60 };
};

const org = (tenant_id: number, orgTotals: Totals): OrgStats => ({ tenant_id, totals: orgTotals, after_hours: null, messages: 0 });

function makeStats(overrides: Partial<Stats> = {}): Stats {
  return {
    granularity: "day",
    first_day: "2026-10-01",
    last_day: "2026-10-24",
    days: 24,
    includes_today: false,
    totals: totals(5),
    previous: totals(4),
    change: { calls: 0.25, handled: 0.25, abandoned: null, seconds: 0.25, average_seconds: 0 },
    outcomes: { completed: 3, transferred: 1, voicemail: 1, abandoned: 0 },
    buckets: [],
    organisations: [],
    by_weekday_hour: [],
    intents: {},
    departments: {},
    people: {},
    ...overrides,
  };
}

const row = (id: number, name: string, overrides: Partial<BoardRow> = {}): BoardRow => ({
  id, name, is_active: true, receptionist_name: "Sarah", ai_voice: "Kore", time_zone: "Asia/Dubai",
  open: true, hours_set: false, reopens: null, hours_today: [], calls_today: 0, call_times_today: [],
  last_call_at: null, live_calls: 0, ai_problems_24h: 0, failed_emails_24h: 0, ...overrides,
});

describe("HeadlineNumbers", () => {
  /** The change line of a tile. */
  const changeOf = (tile: string) =>
    within(screen.getByRole("group", { name: tile })).queryByText(/^(↑|↓|Same as)/)?.textContent ?? null;
  /** Every tile's change line. */
  const changes = () =>
    within(screen.getByRole("region", { name: "Headline numbers" })).queryAllByText(/^(↑|↓|Same as)/).map((p) => p.textContent);

  it("compares with the days before", () => {
    const stats = makeStats({ totals: totals(59), previous: totals(50), change: { ...makeStats().change, calls: 0.18 } });
    renderPage(<HeadlineNumbers stats={stats} />);
    const calls = screen.getByRole("group", { name: "Calls received" });
    expect(calls).toHaveTextContent("59");
    expect(calls).toHaveTextContent("↑ 18% on the 24 days before");
  });

  it("compares today with yesterday by this time", () => {
    const stats = makeStats({
      days: 1, includes_today: true, totals: totals(38), previous: totals(40), change: { ...makeStats().change, calls: -0.05 },
    });
    renderPage(<HeadlineNumbers stats={stats} />);
    expect(screen.getByRole("group", { name: "Calls received" })).toHaveTextContent("↓ 5% on yesterday by this time");
  });

  it("a change on fewer than 10 is the plain difference, never a percentage", () => {
    // 1 call yesterday by this time, 33 today: the server's ratio would read "↑ 3200%".
    const stats = makeStats({
      days: 1, includes_today: true,
      totals: { calls: 33, handled: 30, abandoned: 3, seconds: 1_200, average_seconds: 196 },
      previous: { calls: 1, handled: 1, abandoned: 4, seconds: 300, average_seconds: 8 },
      change: { calls: 32, handled: 29, abandoned: -0.25, seconds: 3, average_seconds: 23.5 },
    });
    renderPage(<HeadlineNumbers stats={stats} />);
    expect(changeOf("Calls received")).toBe("↑ 32 calls on yesterday by this time");
    expect(changeOf("Handled by the receptionist")).toBe("↑ 29 calls on yesterday by this time");
    expect(changeOf("Hung up early")).toBe("↓ 1 call on yesterday by this time");
    expect(changeOf("Minutes on the phone")).toBe("↑ 15 min on yesterday by this time"); // 5 min before, 20 now
    expect(changeOf("Average call")).toBe("↑ 3:08 on yesterday by this time"); // 0:08 before, 3:16 now: the tile's own units
    expect(changes().join(" ")).not.toContain("%");
  });

  it("an average that moves by under a minute is plain seconds, and a drop is shown the same way", () => {
    const stats = makeStats({
      days: 1, includes_today: true,
      totals: { calls: 1, handled: 1, abandoned: 0, seconds: 100, average_seconds: 100 },
      previous: { calls: 1, handled: 1, abandoned: 0, seconds: 55, average_seconds: 55 },
      change: { calls: 0, handled: 0, abandoned: null, seconds: 1, average_seconds: 0.8 },
    });
    renderPage(<HeadlineNumbers stats={stats} />);
    expect(changeOf("Average call")).toBe("↑ 45 s on yesterday by this time");
  });

  it("an average over fewer than 10 calls before is a plain difference too", () => {
    // One 11-second call yesterday by this time, one of 99 seconds today: not "↑ 800%".
    const stats = makeStats({
      days: 1, includes_today: true,
      totals: { calls: 1, handled: 1, abandoned: 0, seconds: 99, average_seconds: 99 },
      previous: { calls: 1, handled: 0, abandoned: 1, seconds: 11, average_seconds: 11 },
      change: { calls: 0, handled: null, abandoned: -1, seconds: 8, average_seconds: 8 },
    });
    renderPage(<HeadlineNumbers stats={stats} />);
    expect(changeOf("Average call")).toBe("↑ 1:28 on yesterday by this time");
    expect(changes().join(" ")).not.toContain("%");
  });

  it("a zero on either side reads sensibly", () => {
    const zero = totals(0);
    const before = (previous: Totals, now: Totals) =>
      renderPage(
        <HeadlineNumbers
          stats={makeStats({ totals: now, previous, change: { calls: null, handled: null, abandoned: null, seconds: null, average_seconds: null } })}
        />,
      );
    const { unmount } = before(zero, zero); // 0 -> 0
    expect(changeOf("Calls received")).toBe("Same as the 24 days before");
    expect(changeOf("Minutes on the phone")).toBe("Same as the 24 days before");
    // An average of no calls isn't a figure: there is nothing to compare.
    expect(changeOf("Average call")).toBeNull();
    unmount();

    const five = before(zero, totals(5)); // 0 -> 5
    expect(changeOf("Calls received")).toBe("↑ 5 calls on the 24 days before");
    expect(changeOf("Minutes on the phone")).toBe("↑ 5 min on the 24 days before");
    expect(changeOf("Average call")).toBeNull();
    expect(changes().join(" ")).not.toMatch(/Infinity|NaN|%/);
    five.unmount();

    before(totals(5), zero); // 5 -> 0
    expect(changeOf("Calls received")).toBe("↓ 5 calls on the 24 days before");
    expect(changeOf("Average call")).toBeNull();
    expect(changes()).toHaveLength(4);
    expect(changes().join(" ")).not.toMatch(/Infinity|NaN|%/);
  });

  it("from 10 up, a change is a percentage", () => {
    const stats = makeStats({
      totals: { calls: 12, handled: 12, abandoned: 0, seconds: 900, average_seconds: 75 },
      previous: { calls: 10, handled: 10, abandoned: 0, seconds: 600, average_seconds: 60 },
      change: { calls: 0.2, handled: 0.2, abandoned: null, seconds: 0.5, average_seconds: 0.25 },
    });
    renderPage(<HeadlineNumbers stats={stats} />);
    expect(changeOf("Calls received")).toBe("↑ 20% on the 24 days before");
    expect(changeOf("Minutes on the phone")).toBe("↑ 50% on the 24 days before"); // 10 min before
    expect(changeOf("Average call")).toBe("↑ 25% on the 24 days before"); // 60 s before
    expect(changeOf("Hung up early")).toBe("Same as the 24 days before"); // 0 -> 0
  });

  it("shows minutes, with hours when there are many, and the average as m:ss", () => {
    renderPage(<HeadlineNumbers stats={makeStats({ totals: { ...totals(212, 41_580), average_seconds: 196 } })} />);
    const minutes = screen.getByRole("group", { name: "Minutes on the phone" });
    expect(minutes).toHaveTextContent("693");
    expect(minutes).toHaveTextContent("11 h 33 min");
    expect(screen.getByRole("group", { name: "Average call" })).toHaveTextContent("3:16");
    expect(screen.getByRole("group", { name: "Handled by the receptionist" })).toHaveTextContent("100% of calls");
  });

  it("tiles carry a sparkline when there are several buckets", () => {
    // The first day had no calls, so its average is 0, not NaN.
    const two = makeStats({ buckets: [bucket(0, "2026-10-01", {}), bucket(1, "2026-10-02", { "1": 3 })] });
    const { unmount } = renderPage(<HeadlineNumbers stats={two} />);
    const tiles = within(screen.getByRole("region", { name: "Headline numbers" })).getAllByRole("group");
    expect(tiles).toHaveLength(5);
    for (const tile of tiles) expect(tile.querySelectorAll('svg[aria-hidden="true"]')).toHaveLength(1);
    const points = [...document.querySelectorAll("polyline")].map((line) => line.getAttribute("points"));
    expect(points).toHaveLength(5);
    expect(points.join(" ")).not.toMatch(/NaN|Infinity/);
    unmount();

    renderPage(<HeadlineNumbers stats={makeStats({ buckets: [bucket(0, "2026-10-01", { "1": 3 })] })} />);
    expect(screen.getByRole("region", { name: "Headline numbers" }).querySelectorAll("svg")).toHaveLength(0);
  });

  it("today's trends stop at the current hour", () => {
    // 24 hourly buckets always come back for one date; the hours still to come are not zero calls.
    const hours = Array.from({ length: 24 }, (_, h) => bucket(h, String(h).padStart(2, "0"), { "1": h + 1 }));
    const today = makeStats({ granularity: "hour", days: 1, includes_today: true, buckets: hours });
    const pointsPerLine = () =>
      [...document.querySelectorAll("polyline")].map((line) => line.getAttribute("points")!.split(" ").length);
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date("2026-10-25T06:30:00Z")); // 10:30 in Dubai, 06:30 in London
      const one = renderPage(<HeadlineNumbers stats={today} zones={["Asia/Dubai"]} />);
      expect(pointsPerLine()).toEqual([11, 11, 11, 11, 11]); // 00 to 10
      one.unmount();

      // The group: the latest local hour among its organisations.
      const group = renderPage(<HeadlineNumbers stats={today} zones={["Europe/London", "Asia/Dubai"]} />);
      expect(pointsPerLine()).toEqual([11, 11, 11, 11, 11]);
      group.unmount();

      // A past date keeps all 24 hours.
      renderPage(<HeadlineNumbers stats={{ ...today, includes_today: false }} zones={["Asia/Dubai"]} />);
      expect(pointsPerLine()).toEqual([24, 24, 24, 24, 24]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("the headline numbers no longer include on the line now", () => {
    renderPage(<HeadlineNumbers stats={makeStats()} />);
    expect(screen.queryByRole("group", { name: "On the line now" })).not.toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Headline numbers" })).getAllByRole("group")).toHaveLength(5);
  });
});

const check = (name: string, status: StatusItem["status"], detail: string | null = null): StatusItem => ({
  name,
  label: name === "telephony" ? "Telephony service" : name,
  status,
  detail,
});
const panelOf = (...items: StatusItem[]): StatusPanel => ({ checked_at: "2026-10-25T06:00:00", items });

describe("StatusPill", () => {
  it("the status pill says what is wrong in plain words", () => {
    const { unmount } = renderPage(
      <StatusPill panel={panelOf(check("telephony", "ok"), check("ai_problems", "warning"), check("email", "not_configured"))} />,
    );
    expect(screen.getByRole("link", { name: "1 thing to look at" })).toHaveAttribute("href", "#server-status");
    unmount();

    const states: [StatusPanel, string][] = [
      [panelOf(check("telephony", "ok"), check("email", "not_configured")), "Calls are being answered"],
      [panelOf(check("telephony", "ok"), check("ai_problems", "warning"), check("disk", "error")), "2 things to look at"],
      [panelOf(check("telephony", "error"), check("ai_problems", "warning")), "Calls aren't being answered"],
      [panelOf(check("telephony", "not_configured"), check("email", "not_configured")), "Live calls are off on this computer"],
    ];
    for (const [panel, words] of states) {
      const view = renderPage(<StatusPill panel={panel} />);
      expect(screen.getByRole("link", { name: words })).toHaveAttribute("href", "#server-status");
      view.unmount();
    }
  });
});

describe("AlertStrip", () => {
  it("the alert strip appears only when calls aren't being answered", () => {
    const first = renderPage(<AlertStrip panel={panelOf(check("telephony", "ok", "Answering on 127.0.0.1:4573"))} detailed />);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    first.unmount();

    const down = panelOf(check("telephony", "error", "Not reachable on 127.0.0.1:4573"));
    const second = renderPage(<AlertStrip panel={down} detailed />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Calls aren't being answered");
    expect(alert).toHaveTextContent("Not reachable on 127.0.0.1:4573");
    expect(within(alert).getByRole("link", { name: /Open System health/ })).toHaveAttribute("href", "/system");
    second.unmount();

    // The check's own detail already says where callers go; the strip doesn't say it twice.
    const said = panelOf(check("telephony", "error", "Not reachable on 127.0.0.1:4573; calls go to the fallback"));
    const third = renderPage(<AlertStrip panel={said} detailed />);
    expect(screen.getByRole("alert").textContent!.match(/fallback/g)).toHaveLength(1);
    third.unmount();

    // Client staff get the plain state, never an address or port, and no way to System health.
    renderPage(<AlertStrip panel={down} detailed={false} />);
    const plain = screen.getByRole("alert");
    expect(plain).toHaveTextContent("Calls aren't being answered");
    expect(plain).toHaveTextContent("Not working");
    expect(plain).not.toHaveTextContent("127.0.0.1");
    expect(within(plain).queryByRole("link")).not.toBeInTheDocument();
  });
});

describe("CallsChart", () => {
  const orgs = (n: number) => Array.from({ length: n }, (_, i) => ({ id: i + 1, name: `Org ${i + 1}` }));

  it("stacks two organisations with a legend and a table of every bucket", () => {
    const stats = makeStats({
      totals: totals(5),
      organisations: [org(1, totals(3)), org(2, totals(2))],
      buckets: [
        bucket(0, "2026-10-01", { "1": 2, "2": 1 }),
        bucket(1, "2026-10-02", { "1": 1, "2": 1 }),
      ],
    });
    renderPage(<CallsChart stats={stats} organisations={orgs(2)} single={false} />);
    expect(within(screen.getByRole("list", { name: "Legend" })).getAllByRole("listitem")).toHaveLength(2);
    const table = screen.getByRole("table", { name: /Calls per day/ });
    const total = within(table).getByRole("row", { name: /^Total/ });
    expect(within(total).getAllByRole("cell").at(-1)).toHaveTextContent("5");
    expect(screen.queryByText("now")).not.toBeInTheDocument();
  });

  it("folds the smallest organisations into Other beyond seven", () => {
    const stats = makeStats({
      organisations: orgs(9).map((o, i) => (org(o.id, totals(20 - i)))),
      buckets: [bucket(0, "2026-10-01", Object.fromEntries(orgs(9).map((o) => [String(o.id), 1])))],
    });
    renderPage(<CallsChart stats={stats} organisations={orgs(9)} single={false} />);
    const legend = within(screen.getByRole("list", { name: "Legend" })).getAllByRole("listitem");
    expect(legend).toHaveLength(8);
    expect(legend.at(-1)).toHaveTextContent("Other");
  });

  it("says so when there were no calls", () => {
    renderPage(<CallsChart stats={makeStats({ totals: totals(0) })} organisations={orgs(1)} single />);
    expect(screen.getByText("No calls in these dates.")).toBeInTheDocument();
  });

  const twoOrganisations = () => ({
    stats: makeStats({
      totals: totals(5),
      organisations: [org(1, totals(3)), org(2, totals(2))],
      buckets: [bucket(0, "2026-10-01", { "1": 2, "2": 1 }), bucket(1, "2026-10-02", { "1": 1, "2": 1 })],
    }),
    organisations: [{ id: 1, name: "Acme Corp" }, { id: 2, name: "Wayne Trading" }],
  });
  /** The colour of every bar segment drawn, in order. */
  const barColours = () =>
    [...document.querySelectorAll<SVGRectElement>("svg rect")].map((r) => r.style.fill).filter(Boolean);
  const tableTotal = () =>
    within(within(screen.getByRole("table", { name: /Calls per day/ })).getByRole("row", { name: /^Total/ }))
      .getAllByRole("cell").at(-1);

  it("the legend hides and shows an organisation", async () => {
    const { stats, organisations } = twoOrganisations();
    const { user } = renderPage(<CallsChart stats={stats} organisations={organisations} single={false} />);
    expect(screen.getByRole("img", { name: "Calls per day, stacked by organisation" })).toBeInTheDocument();
    expect(barColours()).toEqual(["var(--series-1)", "var(--series-2)", "var(--series-1)", "var(--series-2)"]);

    const wayne = screen.getByRole("button", { name: "Wayne Trading" });
    expect(wayne).toHaveAttribute("aria-pressed", "true");
    await user.click(wayne);
    expect(wayne).toHaveAttribute("aria-pressed", "false");
    // Wayne Trading's bars are gone; Acme Corp keeps its own colour.
    expect(barColours()).toEqual(["var(--series-1)", "var(--series-1)"]);
    // The table still lists every organisation, with the same totals.
    const table = screen.getByRole("table", { name: /Calls per day/ });
    expect(within(table).getByRole("columnheader", { name: "Wayne Trading" })).toBeInTheDocument();
    expect(within(table).getByRole("row", { name: /^1 Oct/ })).toHaveTextContent(/^1 Oct213$/);
    expect(tableTotal()).toHaveTextContent("5");

    await user.click(wayne);
    expect(wayne).toHaveAttribute("aria-pressed", "true");
    expect(barColours()).toHaveLength(4);
  });

  it("hiding every organisation says so", async () => {
    const { stats, organisations } = twoOrganisations();
    const { user } = renderPage(<CallsChart stats={stats} organisations={organisations} single={false} />);
    await user.click(screen.getByRole("button", { name: "Acme Corp" }));
    await user.click(screen.getByRole("button", { name: "Wayne Trading" }));
    expect(screen.getByText(/^Every organisation is hidden/)).toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument(); // no empty axes
    expect(barColours()).toEqual([]);
    expect(screen.getAllByRole("button", { pressed: false })).toHaveLength(2); // still there, to show them again
    expect(tableTotal()).toHaveTextContent("5");
  });

  it("the axis reads whole numbers at even steps", () => {
    const axis = () => [...document.querySelectorAll('svg text[text-anchor="end"]')].map((t) => t.textContent);
    const chart = (most: number) =>
      renderPage(
        <CallsChart
          stats={makeStats({
            totals: totals(most + 1),
            organisations: [org(1, totals(most + 1))],
            buckets: [bucket(0, "2026-10-01", { "1": most }), bucket(1, "2026-10-02", { "1": 1 })],
          })}
          organisations={orgs(1)}
          single
        />,
      );
    const fifty = chart(50);
    expect(axis()).toEqual(["0", "10", "20", "30", "40", "50"]); // not 0, 13, 25, 38, 50
    fifty.unmount();
    const three = chart(3);
    expect(axis()).toEqual(["0", "1", "2", "3"]);
    three.unmount();
    chart(1250);
    expect(axis()).toEqual(["0", "500", "1,000", "1,500"]);
  });

  it("the table for screen readers is clipped by a box of its own, so it can't push a phone's page sideways", async () => {
    const { stats, organisations } = twoOrganisations();
    const { user } = renderPage(<CallsChart stats={stats} organisations={organisations} single={false} />);
    // A table can't shrink to sr-only's 1px, so the clipping is on its wrapper.
    const table = screen.getByRole("table", { name: /Calls per day/ });
    expect(table).not.toHaveClass("sr-only");
    expect(table.parentElement).toHaveClass("sr-only");
    // Shown, it scrolls inside the card when it is wider than a phone.
    await user.click(screen.getByRole("button", { name: "Show as a table" }));
    expect(table.parentElement).not.toHaveClass("sr-only");
    expect(table.parentElement).toHaveClass("overflow-x-auto");
  });

  it("a chart of one organisation has no legend and isn't called stacked", () => {
    const stats = makeStats({ organisations: [org(1, totals(5))], buckets: [bucket(0, "2026-10-01", { "1": 5 })] });
    renderPage(<CallsChart stats={stats} organisations={orgs(1)} single />);
    expect(screen.queryByRole("list", { name: "Legend" })).not.toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Calls per day" })).toBeInTheDocument();
  });
});

/** A week of hours with no calls, Monday first, then `calls` set as [weekday, hour, n]. */
function week(...calls: [number, number, number][]): number[][] {
  const grid = Array.from({ length: 7 }, () => Array<number>(24).fill(0));
  for (const [day, hour, n] of calls) grid[day]![hour] = n;
  return grid;
}

/** Monday 19 to Sunday 25 October 2026: every weekday once, so the averages are the counts. */
const oneWeek = { firstDay: "2026-10-19", lastDay: "2026-10-25" };

describe("BusiestTimes", () => {
  it("busiest times reads the grid in a sentence", async () => {
    // Tuesday 10:00 and 11:00 are the busiest; Monday 09:00 is quiet.
    const grid = week([1, 10, 9], [1, 11, 8], [0, 9, 2]);
    expect(busiestSentence(grid)).toBe("Busiest: Tuesdays, 10:00–12:00.");

    const { user } = renderPage(<BusiestTimes grid={grid} {...oneWeek} zoneNote="each organisation on its own clock" />);
    const section = screen.getByRole("region", { name: "Busiest times" });
    expect(section).toHaveTextContent("each organisation on its own clock");
    expect(within(section).getByText(/Tuesdays, 10:00–12:00/)).toBeInTheDocument();
    const heat = within(section).getByRole("img");
    expect(heat).toHaveAccessibleName(/Tuesdays, 10:00–12:00/);
    expect(heat.querySelectorAll(".bg-heat-0")).toHaveLength(7 * 24 - 3); // every hour without a call
    // The key: none, up to the busiest hour's average.
    expect(section).toHaveTextContent(/None.*up to 9\.0 calls an hour, on average/);

    // The same numbers as a table: an hour per row, a column per weekday.
    const table = screen.getByRole("table", { name: /Busiest times/ });
    expect(table).toHaveClass("sr-only");
    expect(table).not.toHaveAccessibleName(/added up/);
    await user.click(within(section).getByRole("button", { name: "Show as a table" }));
    expect(table).not.toHaveClass("sr-only");
    const ten = within(table).getByRole("row", { name: /^10:00/ });
    expect(within(ten).getAllByRole("cell").map((c) => c.textContent))
      .toEqual(["0.0", "9.0", "0.0", "0.0", "0.0", "0.0", "0.0"]);
    expect(within(table).getAllByRole("row")).toHaveLength(25); // the head and 24 hours
  });

  it("averages each weekday over the times it falls in the dates", () => {
    // Monday 19 to Monday 26 October: two Mondays, one of every other day. Monday 10:00 had 10 calls in all
    // (5 a Monday), Tuesday 10:00 had 7: Tuesday is the busier hour, though Monday's total is higher.
    const raw = week([0, 10, 10], [1, 10, 7]);
    expect(weekdaysIn("2026-10-19", "2026-10-26")).toEqual([2, 1, 1, 1, 1, 1, 1]);
    expect(busiestSentence(raw)).toBe("Busiest: Mondays, 10:00–11:00."); // what adding up would say
    expect(busiestSentence(averageByWeekday(raw, "2026-10-19", "2026-10-26"))).toBe("Busiest: Tuesdays, 10:00–11:00.");
    expect(weekdaysIn("2026-10-01", "2026-10-31")).toEqual([4, 4, 4, 5, 5, 5, 4]); // October 2026 starts on a Thursday

    renderPage(<BusiestTimes grid={raw} firstDay="2026-10-19" lastDay="2026-10-26" zoneNote="Dubai time" />);
    const section = screen.getByRole("region", { name: "Busiest times" });
    expect(section).toHaveTextContent("Busiest: Tuesdays, 10:00–11:00.");
    expect(section).toHaveTextContent(/up to 7\.0 calls an hour, on average/);
    expect(within(section).getByTitle("Monday 10:00: 5.0 calls on average")).toBeInTheDocument();
    const ten = within(screen.getByRole("table", { name: /Busiest times/ })).getByRole("row", { name: /^10:00/ });
    expect(within(ten).getAllByRole("cell").map((c) => c.textContent).slice(0, 2)).toEqual(["5.0", "7.0"]);
  });

  it("a short range leaves out the weekdays it doesn't include", () => {
    // Tuesday 20 to Thursday 22 October: no Monday, Friday, Saturday or Sunday.
    const grid = week([1, 9, 3], [2, 9, 1]);
    renderPage(<BusiestTimes grid={grid} firstDay="2026-10-20" lastDay="2026-10-22" zoneNote="Dubai time" />);
    const heat = within(screen.getByRole("region", { name: "Busiest times" })).getByRole("img");
    expect(within(heat).getAllByText("Not in these dates")).toHaveLength(4);
    expect(heat.querySelectorAll("[class*='bg-heat-']")).toHaveLength(3 * 24); // three days drawn, not seven
    const table = screen.getByRole("table", { name: /Busiest times/ });
    expect(within(table).getAllByRole("columnheader").map((th) => th.textContent))
      .toEqual(["Hour", "TueTuesday", "WedWednesday", "ThuThursday"]);
  });

  it("groups weekdays with the same busy hours", () => {
    expect(busiestSentence(week([1, 10, 9], [1, 11, 9], [3, 10, 8], [3, 11, 9], [0, 9, 1])))
      .toBe("Busiest: Tuesdays and Thursdays, 10:00–12:00.");
    expect(busiestSentence(week([0, 9, 5], [4, 14, 5], [4, 15, 5], [5, 23, 5])))
      .toBe("Busiest: Mondays, 09:00–10:00; Fridays, 14:00–16:00; Saturdays, 23:00–24:00.");
    expect(busiestSentence(Array.from({ length: 7 }, (_, d) => week([d, 12, 4])[d]!)))
      .toBe("Busiest: every day, 12:00–13:00.");
  });

  it("says so when there were no calls, or no clear busy time", () => {
    expect(busiestSentence(week())).toBe("No calls in these dates.");
    expect(busiestSentence([])).toBe("No calls in these dates.");
    // A call here and there: no hour stands out.
    expect(busiestSentence(week([0, 9, 1.5], [1, 13, 1.5], [2, 17, 1.5], [3, 8, 1.5], [4, 20, 1.5])))
      .toBe("Calls were spread out: no hour of the week averaged more than 1.5 calls.");

    renderPage(<BusiestTimes grid={week()} {...oneWeek} zoneNote="Dubai time" />);
    const section = screen.getByRole("region", { name: "Busiest times" });
    expect(section).toHaveTextContent("No calls in these dates.");
    expect(within(section).queryByRole("img")).not.toBeInTheDocument();
    expect(within(section).queryByRole("button")).not.toBeInTheDocument();
  });

  it("shows nothing for a single date, which has no grid", () => {
    renderPage(<BusiestTimes grid={[]} firstDay="2026-10-25" lastDay="2026-10-25" zoneNote="Dubai time" />);
    expect(screen.queryByRole("region", { name: "Busiest times" })).not.toBeInTheDocument();
  });

  /** Sunday's cells in the heat grid, by hour: its title, and whether it carries a shade. */
  const sundayCells = () =>
    HOURS.map((h) => {
      const cell = within(screen.getByRole("region", { name: "Busiest times" })).getByTitle(
        new RegExp(`^Sunday ${String(h).padStart(2, "0")}:00: `),
      );
      return { title: cell.getAttribute("title"), shaded: /bg-heat-/.test(cell.className) };
    });
  const HOURS = Array.from({ length: 24 }, (_, h) => h);
  /** The table's Sunday figures, by hour. */
  const sundayColumn = () =>
    within(screen.getByRole("table", { name: /Busiest times/ })).getAllByRole("row").slice(1)
      .map((tr) => within(tr).getAllByRole("cell").at(-1)!.textContent);

  it("today's hours still to come are not yet, never quiet", () => {
    // Monday 19 to Sunday 25 October, Sunday being today and it being 10:30 in Dubai: Sunday falls once, so
    // its hours from 11:00 haven't happened. Monday 10:00 had 3 calls; Sunday 09:00 had 4, 10:00 had 2.
    const grid = week([0, 10, 3], [6, 9, 4], [6, 10, 2]);
    const pinned = averageByWeekday(grid, oneWeek.firstDay, oneWeek.lastDay, 10);
    expect(pinned[6]!.slice(0, 11)).toEqual([0, 0, 0, 0, 0, 0, 0, 0, 0, 4, 2]);
    expect(pinned[6]!.slice(11)).toEqual(Array(13).fill(null)); // not yet
    expect(pinned[0]![10]).toBe(3); // the other days are whole
    expect(busiestSentence(pinned)).toBe("Busiest: Sundays, 09:00–10:00.");

    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date("2026-10-25T06:30:00Z")); // 10:30 in Dubai, 06:30 in London
      const one = renderPage(
        <BusiestTimes grid={grid} {...oneWeek} includesToday zones={["Asia/Dubai"]} zoneNote="Dubai time" />,
      );
      const cells = sundayCells();
      // Up to and including the current hour: shaded, a quiet hour reading 0.
      expect(cells.slice(0, 11).every((c) => c.shaded)).toBe(true);
      expect(cells[0]!.title).toBe("Sunday 00:00: 0.0 calls on average");
      expect(cells[10]!.title).toBe("Sunday 10:00: 2.0 calls on average");
      // Later today: no shade, and not yet rather than none.
      expect(cells.slice(11)).toEqual(HOURS.slice(11).map((h) => ({ title: `Sunday ${h}:00: not yet`, shaded: false })));
      const heat = within(screen.getByRole("region", { name: "Busiest times" })).getByRole("img");
      expect(heat.querySelectorAll("[class*='bg-heat-']")).toHaveLength(7 * 24 - 13);
      expect(heat).toHaveAccessibleName(/Busiest: Sundays, 09:00–10:00\./);
      // The table leaves them out of its numbers too.
      const sunday = sundayColumn();
      expect(sunday.slice(9, 11)).toEqual(["4.0", "2.0"]);
      expect(sunday.slice(11)).toEqual(Array(13).fill("—Not yet"));
      one.unmount();

      // The group: the latest local hour among its organisations.
      const group = renderPage(
        <BusiestTimes grid={grid} {...oneWeek} includesToday zones={["Europe/London", "Asia/Dubai"]} zoneNote="each" />,
      );
      expect(sundayCells().filter((c) => !c.shaded)).toHaveLength(13);
      group.unmount();

      // Dates that end before today keep every hour.
      renderPage(<BusiestTimes grid={grid} {...oneWeek} zones={["Asia/Dubai"]} zoneNote="Dubai time" />);
      expect(sundayCells().every((c) => c.shaded)).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });

  it("today's hours still to come average over the other times its weekday falls", () => {
    // Monday 12 to Sunday 25 October: two Sundays, today the second, at 10:30 in Dubai. Last Sunday 20:00 had
    // 12 calls; today hasn't reached 20:00, so that is 12 an average Sunday, busier than Monday 10:00's 16 over
    // two Mondays. Sunday 10:00 has happened twice: 6 calls is 3 a Sunday.
    const grid = week([0, 10, 16], [6, 10, 6], [6, 20, 12]);
    const firstDay = "2026-10-12";
    const lastDay = "2026-10-25";
    expect(busiestSentence(averageByWeekday(grid, firstDay, lastDay))).toBe("Busiest: Mondays, 10:00–11:00.");
    const pinned = averageByWeekday(grid, firstDay, lastDay, 10);
    expect(pinned[6]![10]).toBe(3);
    expect(pinned[6]![20]).toBe(12);
    expect(pinned[6]![23]).toBe(0); // not yet today, but last Sunday was quiet then
    expect(pinned[0]![10]).toBe(8);
    expect(busiestSentence(pinned)).toBe("Busiest: Sundays, 20:00–21:00.");

    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date("2026-10-25T06:30:00Z"));
      renderPage(
        <BusiestTimes grid={grid} firstDay={firstDay} lastDay={lastDay} includesToday zones={["Asia/Dubai"]}
                      zoneNote="Dubai time" />,
      );
      const section = screen.getByRole("region", { name: "Busiest times" });
      expect(section).toHaveTextContent("Busiest: Sundays, 20:00–21:00.");
      expect(within(section).getByTitle("Sunday 20:00: 12.0 calls on average")).toHaveClass("bg-heat-5");
      expect(sundayCells().every((c) => c.shaded)).toBe(true); // last Sunday stands in for the hours to come
      expect(sundayColumn().slice(10, 11)).toEqual(["3.0"]);
    } finally {
      vi.useRealTimers();
    }
  });
});

/** The rows of a ranked list as [label, count, percentage]. */
const rankedRows = (name: string) =>
  within(screen.getByRole("region", { name })).getAllByRole("listitem").map((li) => {
    const [label, figures] = [...li.children].filter((c) => c.getAttribute("aria-hidden") !== "true");
    const [n, pct] = figures!.textContent!.split(" ");
    return [label!.textContent, n, pct];
  });

describe("WhatCallersWanted", () => {
  it("what callers wanted labels intents and ranks them", () => {
    renderPage(<WhatCallersWanted intents={{ sales: 2, billing_inquiry: 5, none: 1, callback_request: 1 }} />);
    const section = screen.getByRole("region", { name: "What callers wanted" });
    expect(section).toHaveTextContent("9 calls");
    const rows = rankedRows("What callers wanted");
    // Busiest first; a reason we have no label for reads as words; "No reason recorded" comes last.
    expect(rows.map(([label]) => label)).toEqual(["Billing question", "Sales", "Callback request", "No reason recorded"]);
    expect(rows.map(([, n]) => n)).toEqual(["5", "2", "1", "1"]);
    const percentages = rows.map(([, , pct]) => Number(pct!.replace("%", "")));
    expect(percentages[0]).toBe(56);
    expect(percentages.reduce((a, b) => a + b, 0)).toBe(100);
  });

  it("keeps the catch-alls after the reasons", () => {
    renderPage(<WhatCallersWanted intents={{ other: 9, none: 7, support_request: 3, general: 2 }} />);
    expect(rankedRows("What callers wanted").map(([label]) => label))
      .toEqual(["Support", "General enquiry", "Something else", "No reason recorded"]);
  });

  it("says so when there were no calls", () => {
    renderPage(<WhatCallersWanted intents={{}} />);
    const section = screen.getByRole("region", { name: "What callers wanted" });
    expect(section).toHaveTextContent("No calls in these dates.");
    expect(within(section).queryByRole("list")).not.toBeInTheDocument();
  });
});

describe("ByDepartment", () => {
  it("transfers by department", () => {
    renderPage(<ByDepartment departments={{ billing: 3, "ext 1999": 1 }} />);
    const section = screen.getByRole("region", { name: "Put through to staff" });
    expect(section).toHaveTextContent("4 calls, by department");
    // A department reads as words; an extension that no longer maps to one is shown as given.
    expect(rankedRows("Put through to staff")).toEqual([["Billing", "3", "75%"], ["ext 1999", "1", "25%"]]);
  });

  it("lines up with how calls ended beside it", () => {
    renderPage(
      <>
        <CallOutcomes outcomes={{ completed: 3, transferred: 1, voicemail: 1, abandoned: 0 }} />
        <ByDepartment departments={{ billing: 1 }} />
      </>,
    );
    const ended = within(screen.getByRole("region", { name: "How calls ended" })).getAllByRole("listitem")[0]!;
    const put = within(screen.getByRole("region", { name: "Put through to staff" })).getAllByRole("listitem")[0]!;
    expect(ended.className).toBe(put.className); // the same label, bar and figure columns
    expect(ended).toHaveTextContent(/^Answered and done3$/);
  });

  it("says so when nobody was put through", () => {
    renderPage(<ByDepartment departments={{}} />);
    expect(screen.getByRole("region", { name: "Put through to staff" }))
      .toHaveTextContent("Nobody was put through to staff in these dates.");
  });
});

describe("ServerStatusPanel", () => {
  const panel = (overrides: Partial<StatusPanel["items"][number]>[] = []): StatusPanel => ({
    checked_at: new Date(Date.now() - 20_000).toISOString().replace("Z", ""),
    items: [
      { name: "telephony", label: "Telephony service", status: "ok", detail: "Answering on 127.0.0.1:4573" },
      { name: "ai_problems", label: "AI problems (24 h)", status: "warning", detail: "1 call lost the AI" },
      ...overrides.map((o) => ({ name: "x", label: "X", status: "ok" as const, detail: null, ...o })),
    ],
  });

  it("says calls aren't being answered when telephony is down", () => {
    const down = panel();
    down.items[0] = { ...down.items[0]!, status: "error" };
    renderPage(<ServerStatusPanel panel={down} detailed />);
    expect(screen.getByText(/Calls aren't being answered/)).toBeInTheDocument();
    // Spaced like the page's "updated N s ago".
    expect(screen.getByText(/Calls aren't being answered/)).toHaveTextContent(/checked \d+ s ago$/);
    expect(screen.getByText("Not working")).toBeInTheDocument();
    expect(screen.getByText(/2 things to look at/)).toBeInTheDocument();
  });

  it("says live calls are off, not failing, when telephony is off on purpose", () => {
    const off = panel();
    off.items = off.items.filter((i) => i.name !== "ai_problems" && i.name !== "email");
    off.items[0] = { ...off.items[0]!, status: "not_configured", detail: "Not started on this computer." };
    renderPage(<ServerStatusPanel panel={off} detailed />);
    expect(screen.getByText(/Live calls are off on this computer/)).toBeInTheDocument();
    expect(screen.queryByText(/Calls are being answered/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Calls aren't being answered/)).not.toBeInTheDocument();
  });

  it("gives client staff plain states only", () => {
    const plain = panel();
    plain.items = plain.items.map((i) => ({ ...i, detail: null }));
    renderPage(<ServerStatusPanel panel={plain} detailed={false} />);
    expect(screen.getByText(/Calls are being answered/)).toBeInTheDocument();
    expect(screen.getByText("Working")).toBeInTheDocument();
    expect(screen.getByText("Something to look at")).toBeInTheDocument();
    expect(screen.queryByText(/127\.0\.0\.1/)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /System health/ })).not.toBeInTheDocument();
  });

  it("lists things to look at for the super admin, each with a way to fix it", () => {
    renderPage(<ServerStatusPanel panel={panel()} board={[row(8, "Wayne Trading", { failed_emails_24h: 2 })]} detailed />);
    expect(screen.getByRole("link", { name: /System health/ })).toHaveAttribute("href", "/system");
    expect(screen.getByRole("link", { name: "Check email notifications" })).toHaveAttribute(
      "href",
      "/settings/email-summaries?tenant_id=8#notifications",
    );
  });
});

describe("ByOrganisation", () => {
  it("lists the busiest first, each linking to its dashboard", () => {
    const stats = makeStats({
      organisations: [org(8, totals(9)), org(7, totals(5))],
    });
    renderPage(<ByOrganisation stats={stats} board={[row(7, "Acme Corp"), row(8, "Wayne Trading")]} />);
    const table = screen.getByRole("table", { name: "By organisation" });
    const links = within(table).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(["Wayne Trading", "Acme Corp"]);
    expect(links[0]).toHaveAttribute("href", "/organisations/8");
  });

  it("shows today's strip only when the chosen date is today", () => {
    const board = [row(7, "Acme Corp", { hours_set: true, hours_today: [["09:00", "18:00"]] })];
    const one = { organisations: [org(7, totals(2))], granularity: "hour" as const, days: 1 };
    const { unmount } = renderPage(<ByOrganisation stats={makeStats({ ...one, includes_today: false })} board={board} />);
    expect(screen.queryByRole("columnheader", { name: /00–24/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /Open 09:00 to 18:00/ })).not.toBeInTheDocument();
    unmount();

    renderPage(<ByOrganisation stats={makeStats({ ...one, includes_today: true })} board={board} />);
    expect(screen.getByRole("columnheader", { name: "Today, 00–24" })).toBeInTheDocument();
    expect(screen.getAllByRole("img", { name: /Open 09:00 to 18:00/ }).length).toBeGreaterThan(0);
  });

  it("stacks each organisation on phones, so nothing scrolls sideways", () => {
    const stats = makeStats({
      organisations: [org(8, totals(9)), org(7, totals(5))],
    });
    renderPage(<ByOrganisation stats={stats} board={[row(7, "Acme Corp"), row(8, "Wayne Trading")]} />);
    const list = screen.getByRole("list", { name: "By organisation" });
    expect(list).toHaveClass("md:hidden");
    const items = within(list).getAllByRole("listitem");
    expect(items.map((li) => within(li).getByRole("link").textContent)).toEqual(["Wayne Trading", "Acme Corp"]);
    expect(items[0]).toHaveTextContent("9 calls");
    expect(items[0]).toHaveTextContent("9 min");
    expect(screen.getByRole("table", { name: "By organisation" }).closest(".hidden")).toHaveClass("md:block");
  });

  it("the last call carries its zone, as the local time does", () => {
    const stats = makeStats({ organisations: [org(7, totals(3)), org(8, totals(1))] });
    const board = [
      row(7, "Acme Corp", { calls_today: 3, last_call_at: "2026-10-24T14:11:00" }), // 18:11 in Dubai
      row(8, "Wayne Trading", { time_zone: "Europe/London", calls_today: 0, last_call_at: "2026-10-23T09:30:00" }),
    ];
    renderPage(<ByOrganisation stats={stats} board={board} />);
    const table = screen.getByRole("table", { name: "By organisation" });
    const heads = within(table).getAllByRole("columnheader").map((th) => th.textContent);
    const cell = (name: string, column: string) =>
      within(within(table).getByRole("link", { name }).closest("tr")!).getAllByRole("cell")[heads.indexOf(column)]!;
    expect(cell("Acme Corp", "Last call")).toHaveTextContent(/^18:11 GST$/);
    expect(cell("Acme Corp", "Local time")).toHaveTextContent(/GST$/);
    // An earlier day is a date on the organisation's calendar.
    expect(cell("Wayne Trading", "Last call")).toHaveTextContent(/^23 Oct$/);
    // Phones say the same.
    const items = within(screen.getByRole("list", { name: "By organisation" })).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Last call 18:11 GST");
  });

  it("the organisation table sorts by a column", async () => {
    const stats = makeStats({
      organisations: [
        { ...org(7, totals(9)), messages: 1 },
        { ...org(8, totals(5)), messages: 4 },
        { ...org(9, totals(2)), messages: 2 },
      ],
    });
    const board = [row(7, "Acme Corp"), row(8, "Wayne Trading"), row(9, "Northwind Dental")];
    const { user } = renderPage(<ByOrganisation stats={stats} board={board} />);
    const table = screen.getByRole("table", { name: "By organisation" });
    const list = screen.getByRole("list", { name: "By organisation" });
    const order = () => within(table).getAllByRole("link").map((l) => l.textContent);
    const phoneOrder = () => within(list).getAllByRole("link").map((l) => l.textContent);
    const head = (name: string) => within(table).getByRole("columnheader", { name });

    // Every number sorts; busiest first to begin with.
    expect(within(table).getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Calls", "Handled", "Hung up", "Minutes", "Avg call", "After hours", "Messages",
    ]);
    expect(order()).toEqual(["Acme Corp", "Wayne Trading", "Northwind Dental"]);
    expect(head("Calls")).toHaveAttribute("aria-sort", "descending");
    expect(head("Messages")).toHaveAttribute("aria-sort", "none");
    expect(screen.getByText("sorted by calls, most first")).toBeInTheDocument();

    // A number's first click puts the most first; the next flips it. Phones follow the same order.
    await user.click(within(table).getByRole("button", { name: "Messages" }));
    expect(order()).toEqual(["Wayne Trading", "Northwind Dental", "Acme Corp"]);
    expect(head("Messages")).toHaveAttribute("aria-sort", "descending");
    expect(head("Calls")).toHaveAttribute("aria-sort", "none");
    expect(phoneOrder()).toEqual(order());
    expect(screen.getByText("sorted by messages, most first")).toBeInTheDocument();

    await user.click(within(table).getByRole("button", { name: "Messages" }));
    expect(order()).toEqual(["Acme Corp", "Northwind Dental", "Wayne Trading"]);
    expect(head("Messages")).toHaveAttribute("aria-sort", "ascending");
    expect(phoneOrder()).toEqual(order());
    expect(screen.getByText("sorted by messages, fewest first")).toBeInTheDocument();

    await user.click(within(table).getByRole("button", { name: "Handled" }));
    expect(screen.getByText("sorted by calls handled, most first")).toBeInTheDocument();
  });

  it("after hours shows a dash without opening hours", async () => {
    const stats = makeStats({
      organisations: [
        { ...org(7, totals(9)), after_hours: 3, messages: 2 },
        { ...org(8, totals(5)), after_hours: null, messages: 1 },
        { ...org(9, totals(4)), after_hours: 0, messages: 0 },
      ],
    });
    const board = [row(7, "Acme Corp"), row(8, "Wayne Trading"), row(9, "Northwind Dental")];
    const { user } = renderPage(<ByOrganisation stats={stats} board={board} />);
    const table = screen.getByRole("table", { name: "By organisation" });
    const heads = within(table).getAllByRole("columnheader").map((th) => th.textContent);
    const cell = (name: string, column: string) => {
      const tr = within(table).getByRole("link", { name }).closest("tr")!;
      return within(tr).getAllByRole("cell")[heads.indexOf(column)]!;
    };
    expect(cell("Acme Corp", "After hours")).toHaveTextContent(/^3$/);
    expect(cell("Acme Corp", "Messages")).toHaveTextContent(/^2$/);
    expect(cell("Northwind Dental", "After hours")).toHaveTextContent(/^0$/);
    // No opening hours: a dash, never a misleading 0, and words for screen readers.
    const none = cell("Wayne Trading", "After hours");
    expect(within(none).getByText("—")).toHaveAttribute("aria-hidden", "true");
    expect(within(none).getByText("No opening hours set")).toHaveClass("sr-only");

    // An organisation without hours has no count to rank, so it goes last whichever way the column sorts.
    const order = () => within(table).getAllByRole("link").map((l) => l.textContent);
    await user.click(within(table).getByRole("button", { name: "After hours" }));
    expect(order()).toEqual(["Acme Corp", "Northwind Dental", "Wayne Trading"]);
    await user.click(within(table).getByRole("button", { name: "After hours" }));
    expect(order()).toEqual(["Northwind Dental", "Acme Corp", "Wayne Trading"]);
    await user.click(within(table).getByRole("button", { name: "After hours" }));

    // Phones: both new figures in the summary line; after hours left out when there are no hours.
    const items = within(screen.getByRole("list", { name: "By organisation" })).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("9 calls · 9 min · 2 messages · 3 after hours");
    expect(items[2]).toHaveTextContent("5 calls · 5 min · 1 message");
    expect(items[2]).not.toHaveTextContent("after hours");
  });
});

describe("ByPerson", () => {
  it("ranks the people callers were put through to, by the names as given", () => {
    renderPage(<ByPerson people={{ "Sam Lee": 1, "John Smith": 3 }} />);
    const section = screen.getByRole("region", { name: "Put through to people" });
    expect(section).toHaveTextContent("4 calls, by person");
    expect(rankedRows("Put through to people")).toEqual([["John Smith", "3", "75%"], ["Sam Lee", "1", "25%"]]);
  });

  it("shows at most ten rows, the quietest people together in the last", () => {
    // Person A had 12 calls, Person B 11, down to Person L with 1.
    const people = Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`Person ${String.fromCharCode(65 + i)}`, 12 - i]));
    renderPage(<ByPerson people={people} />);
    const rows = rankedRows("Put through to people");
    expect(rows).toHaveLength(10);
    expect(rows[0]!.slice(0, 2)).toEqual(["Person A", "12"]);
    expect(rows[8]!.slice(0, 2)).toEqual(["Person I", "4"]);
    expect(rows[9]!.slice(0, 2)).toEqual(["3 other people", "6"]);
    expect(screen.getByRole("region", { name: "Put through to people" })).toHaveTextContent("78 calls, by person");
  });

  it("shows nothing when nobody was put through by name", () => {
    renderPage(<ByPerson people={{}} />);
    expect(screen.queryByRole("region", { name: "Put through to people" })).not.toBeInTheDocument();
  });
});
