import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { BoardRow } from "@/features/board/api";
import { renderPage } from "@/test/render";
import type { Stats, StatusPanel, Totals } from "./api";
import { ByOrganisation } from "./ByOrganisation";
import { CallsChart } from "./CallsChart";
import { HeadlineNumbers } from "./HeadlineNumbers";
import { ServerStatusPanel } from "./ServerStatusPanel";

const totals = (calls: number, seconds = calls * 60): Totals => ({
  calls,
  handled: calls,
  abandoned: 0,
  seconds,
  average_seconds: calls ? Math.round(seconds / calls) : 0,
});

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
    renderPage(<HeadlineNumbers stats={makeStats({ change: { ...makeStats().change, calls: 0.18 } })} live={2} />);
    const calls = screen.getByRole("group", { name: "Calls received" });
    expect(calls).toHaveTextContent("5");
    expect(calls).toHaveTextContent("↑ 18% on the 24 days before");
    expect(screen.getByRole("group", { name: "On the line now" })).toHaveTextContent("2");
  });

  it("says nothing about a change when there was nothing before", () => {
    renderPage(<HeadlineNumbers stats={makeStats({ change: { ...makeStats().change, calls: null } })} live={0} />);
    expect(screen.getByRole("group", { name: "Calls received" })).not.toHaveTextContent("%");
  });

  it("compares today with yesterday by this time", () => {
    const stats = makeStats({ days: 1, includes_today: true, change: { ...makeStats().change, calls: -0.05 } });
    renderPage(<HeadlineNumbers stats={stats} live={0} />);
    expect(screen.getByRole("group", { name: "Calls received" })).toHaveTextContent("↓ 5% on yesterday by this time");
  });

  it("shows minutes, with hours when there are many, and the average as m:ss", () => {
    renderPage(<HeadlineNumbers stats={makeStats({ totals: { ...totals(212, 41_580), average_seconds: 196 } })} live={0} />);
    const minutes = screen.getByRole("group", { name: "Minutes on the phone" });
    expect(minutes).toHaveTextContent("693");
    expect(minutes).toHaveTextContent("11 h 33 min");
    expect(screen.getByRole("group", { name: "Average call" })).toHaveTextContent("3:16");
    expect(screen.getByRole("group", { name: "Handled by the receptionist" })).toHaveTextContent("100% of calls");
  });
});

describe("CallsChart", () => {
  const orgs = (n: number) => Array.from({ length: n }, (_, i) => ({ id: i + 1, name: `Org ${i + 1}` }));

  it("stacks two organisations with a legend and a table of every bucket", () => {
    const stats = makeStats({
      totals: totals(5),
      organisations: [{ tenant_id: 1, totals: totals(3) }, { tenant_id: 2, totals: totals(2) }],
      buckets: [
        { index: 0, label: "2026-10-01", counts: { "1": 2, "2": 1 } },
        { index: 1, label: "2026-10-02", counts: { "1": 1, "2": 1 } },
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
      organisations: orgs(9).map((o, i) => ({ tenant_id: o.id, totals: totals(20 - i) })),
      buckets: [{ index: 0, label: "2026-10-01", counts: Object.fromEntries(orgs(9).map((o) => [String(o.id), 1])) }],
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
      organisations: [{ tenant_id: 8, totals: totals(9) }, { tenant_id: 7, totals: totals(5) }],
    });
    renderPage(<ByOrganisation stats={stats} board={[row(7, "Acme Corp"), row(8, "Wayne Trading")]} />);
    const table = screen.getByRole("table", { name: "By organisation" });
    const links = within(table).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(["Wayne Trading", "Acme Corp"]);
    expect(links[0]).toHaveAttribute("href", "/organisations/8");
  });

  it("shows today's strip only when the chosen date is today", () => {
    const board = [row(7, "Acme Corp", { hours_set: true, hours_today: [["09:00", "18:00"]] })];
    const one = { organisations: [{ tenant_id: 7, totals: totals(2) }], granularity: "hour" as const, days: 1 };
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
      organisations: [{ tenant_id: 8, totals: totals(9) }, { tenant_id: 7, totals: totals(5) }],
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
