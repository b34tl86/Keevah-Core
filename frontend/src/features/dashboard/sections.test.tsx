import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { BoardRow } from "@/features/board/api";
import { renderPage } from "@/test/render";
import { AlertStrip } from "./AlertStrip";
import type { Bucket, OrgStats, Stats, StatusItem, StatusPanel, Totals } from "./api";
import { ByOrganisation } from "./ByOrganisation";
import { CallsChart } from "./CallsChart";
import { HeadlineNumbers } from "./HeadlineNumbers";
import { ServerStatusPanel } from "./ServerStatusPanel";
import { StatusPill } from "./StatusPill";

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
    ...overrides,
  };
}

const row = (id: number, name: string, overrides: Partial<BoardRow> = {}): BoardRow => ({
  id, name, is_active: true, receptionist_name: "Sarah", ai_voice: "Kore", time_zone: "Asia/Dubai",
  open: true, hours_set: false, reopens: null, hours_today: [], calls_today: 0, call_times_today: [],
  last_call_at: null, live_calls: 0, ai_problems_24h: 0, failed_emails_24h: 0, ...overrides,
});

describe("HeadlineNumbers", () => {
  it("compares with the days before", () => {
    renderPage(<HeadlineNumbers stats={makeStats({ change: { ...makeStats().change, calls: 0.18 } })} />);
    const calls = screen.getByRole("group", { name: "Calls received" });
    expect(calls).toHaveTextContent("5");
    expect(calls).toHaveTextContent("↑ 18% on the 24 days before");
  });

  it("says nothing about a change when there was nothing before", () => {
    renderPage(<HeadlineNumbers stats={makeStats({ change: { ...makeStats().change, calls: null } })} />);
    expect(screen.getByRole("group", { name: "Calls received" })).not.toHaveTextContent("%");
  });

  it("compares today with yesterday by this time", () => {
    const stats = makeStats({ days: 1, includes_today: true, change: { ...makeStats().change, calls: -0.05 } });
    renderPage(<HeadlineNumbers stats={stats} />);
    expect(screen.getByRole("group", { name: "Calls received" })).toHaveTextContent("↓ 5% on yesterday by this time");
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
      "/settings/reception?tenant_id=8#notifications",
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
});
