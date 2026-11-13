import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { SettingsLayout } from "@/features/settings/SettingsLayout";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { CostRates, CostRatesUpdate, PlatformUsage } from "@/types/api";
import { PlatformUsagePage } from "./PlatformUsagePage";

const routes: RouteObject[] = [
  {
    path: "/settings",
    element: <SettingsLayout />,
    children: [
      { path: "platform-usage", element: <PlatformUsagePage /> },
      { path: "reception", element: <p>Reception page</p> },
    ],
  },
];

const SEPTEMBER: PlatformUsage = {
  month: "2026-09",
  currency: "USD",
  rate: { per_minute: 0.015, per_call: 0.002 },
  rows: [
    { tenant_id: 7, name: "Acme Corp", calls: 1200, minutes: 3400, estimated_cost: 53.4 },
    { tenant_id: 8, name: "Globex", calls: 3, minutes: 5, estimated_cost: 0.08 },
  ],
  totals: { calls: 1203, minutes: 3405, estimated_cost: 53.48 },
};

const NO_RATES: PlatformUsage = {
  ...SEPTEMBER,
  rate: null,
  rows: SEPTEMBER.rows.map((r) => ({ ...r, estimated_cost: null })),
  totals: { ...SEPTEMBER.totals, estimated_cost: null },
};

/**
 * Answers the page's requests; returns the months asked for (null: none, so the API's own) and the rates saved.
 * `thisMonth` is the API's month when none is asked for (the month in UTC+14).
 */
function mockPlatform({
  usage = SEPTEMBER,
  rates = { currency: "USD", periods: [{ from_month: "2026-01", per_minute: 0.01, per_call: 0 }] },
  thisMonth = "2026-10",
}: { usage?: PlatformUsage; rates?: CostRates; thisMonth?: string } = {}) {
  const months: Array<string | null> = [];
  const saved: CostRatesUpdate[] = [];
  server.use(
    http.get("/api/system/usage", ({ request }) => {
      const asked = new URL(request.url).searchParams.get("month");
      months.push(asked);
      return HttpResponse.json({ ...usage, month: asked ?? thisMonth });
    }),
    http.get("/api/system/ai-cost-rates", () => HttpResponse.json(rates)),
    http.put("/api/system/ai-cost-rates", async ({ request }) => {
      const body = (await request.json()) as CostRatesUpdate;
      saved.push(body);
      return HttpResponse.json<CostRates>({
        currency: body.currency,
        periods: [...rates.periods, { from_month: "2026-10", per_minute: body.per_minute, per_call: body.per_call }],
      });
    }),
    http.get("/api/tenants", () => HttpResponse.json([makeTenant()])),
    http.get("/api/board", () => HttpResponse.json({ generated_at: "2026-10-26T10:00:00", organisations: [] })),
  );
  return { months, saved };
}

const superMe = makeMe("super_admin");
const renderPlatform = (path = "/settings/platform-usage?month=2026-09") => renderRoutes(routes, { me: superMe, path });

// "This month" is October 2026 on every test's clock.
beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date("2026-10-26T10:00:00Z") });
});
afterEach(() => {
  vi.useRealTimers();
});

describe("AI cost", () => {
  it("platform usage month picker, rows, totals and estimated cost", async () => {
    const { months } = mockPlatform();
    const { user, router } = renderPlatform();

    expect(await screen.findByRole("heading", { level: 1, name: "AI cost" })).toBeInTheDocument();
    const picker = screen.getByRole("combobox", { name: "Month" });
    expect(picker).toHaveValue("2026-09");
    expect(within(picker).getAllByRole("option")[0]).toHaveTextContent("October 2026");

    const table = await screen.findByRole("table", { name: "By organisation, September 2026" });
    expect(within(table).getAllByRole("columnheader").map((th) => th.textContent)).toEqual([
      "Organisation",
      "Calls",
      "Minutes",
      "Estimated cost (USD)",
    ]);
    const [, acme, globex, total] = within(table).getAllByRole("row");
    const cells = (row: HTMLElement) => [
      within(row).getByRole("rowheader").textContent,
      ...within(row).getAllByRole("cell").map((td) => td.textContent),
    ];
    expect(cells(acme!)).toEqual(["Acme Corp", "1,200", "3,400", "53.40"]);
    expect(cells(globex!)).toEqual(["Globex", "3", "5", "0.08"]);
    expect(cells(total!)).toEqual(["Total", "1,203", "3,405", "53.48"]);
    expect(
      screen.getByText("Estimated at USD 0.015 a minute and USD 0.002 a call, the rates in force in September 2026."),
    ).toBeInTheDocument();

    await user.selectOptions(picker, "August 2026");
    expect(router.state.location.search).toBe("?month=2026-08");
    await screen.findByRole("table", { name: "By organisation, August 2026" });
    expect(months).toEqual(["2026-09", "2026-08"]);
  });

  it("opens on this month when none is chosen", async () => {
    const { months } = mockPlatform();
    renderPlatform("/settings/platform-usage");

    await screen.findByRole("table", { name: "By organisation, October 2026" });
    expect(screen.getByRole("combobox", { name: "Month" })).toHaveValue("2026-10");
    expect(months).toEqual([null]);
  });

  it("with none chosen, asks the API which month and shows that one", async () => {
    // 21:00 UTC on 31 October is already 1 November in UTC+14, where the API's "this month" is.
    vi.setSystemTime(new Date("2026-10-31T21:00:00Z"));
    const { months } = mockPlatform({ thisMonth: "2026-11" });
    renderPlatform("/settings/platform-usage");

    await screen.findByRole("table", { name: "By organisation, November 2026" });
    // Asked once, without a month: the page doesn't work one out itself.
    expect(months).toEqual([null]);
    const picker = screen.getByRole("combobox", { name: "Month" });
    expect(picker).toHaveValue("2026-11");
    expect(within(picker).getAllByRole("option")[0]).toHaveTextContent("November 2026");
    expect(screen.getByRole("link", { name: "Download CSV" })).toHaveAttribute(
      "href",
      "/api/system/usage?month=2026-11&format=csv",
    );
  });

  it("the rates form starts from the rates in force in the API's month", async () => {
    // A rate saved now applies from November (UTC+14), though it's still October in UTC.
    vi.setSystemTime(new Date("2026-10-31T21:00:00Z"));
    mockPlatform({
      thisMonth: "2026-11",
      rates: {
        currency: "USD",
        periods: [
          { from_month: "2026-01", per_minute: 0.01, per_call: 0 },
          { from_month: "2026-11", per_minute: 0.02, per_call: 0.001 },
        ],
      },
    });
    renderPlatform("/settings/platform-usage");

    const form = await screen.findByRole("region", { name: "AI cost rates" });
    await waitFor(() => expect(within(form).getByLabelText("Per minute")).toHaveValue("0.02"));
    expect(within(form).getByLabelText("Per call")).toHaveValue("0.001");
  });

  it("CSV download link carries the month", async () => {
    mockPlatform();
    const { user } = renderPlatform();

    const link = await screen.findByRole("link", { name: "Download CSV" });
    expect(link).toHaveAttribute("href", "/api/system/usage?month=2026-09&format=csv");
    expect(link).toHaveAttribute("download");
    await user.selectOptions(screen.getByRole("combobox", { name: "Month" }), "August 2026");
    expect(screen.getByRole("link", { name: "Download CSV" })).toHaveAttribute(
      "href",
      "/api/system/usage?month=2026-08&format=csv",
    );
  });

  it("rates form saves and says it applies from this month", async () => {
    const { saved, months } = mockPlatform();
    const { user } = renderPlatform();

    const form = await screen.findByRole("region", { name: "AI cost rates" });
    await user.click(within(form).getByRole("button", { name: "More about AI cost rates" }));
    expect(screen.getByText(/A change applies from this month on; earlier months keep the rates they had\./)).toBeInTheDocument();
    // One currency for every month: a new one relabels the old estimates; it doesn't convert them.
    expect(
      within(form).getByText(/There's one currency for every month: changing it relabels earlier months' estimates, without converting them\./),
    ).toBeInTheDocument();
    const currency = await within(form).findByLabelText("Currency");
    await waitFor(() => expect(currency).toHaveValue("USD"));
    expect(within(form).getByLabelText("Per minute")).toHaveValue("0.01");
    expect(within(form).getByLabelText("Per call")).toHaveValue("0");

    await user.clear(currency);
    await user.type(currency, "aed");
    await user.clear(within(form).getByLabelText("Per minute"));
    await user.type(within(form).getByLabelText("Per minute"), "0.015");
    const asked = months.length;
    await user.click(within(form).getByRole("button", { name: "Save rates" }));

    expect(await screen.findByText("AI cost rates saved. They apply from October 2026; earlier months keep theirs.")).toBeInTheDocument();
    expect(saved).toEqual([{ currency: "AED", per_minute: 0.015, per_call: 0 }]);
    // The table's estimate is asked for again, with the new rates.
    await waitFor(() => expect(months.length).toBeGreaterThan(asked));
  });

  it("explains a rate or currency it can't use, and sends nothing", async () => {
    const { saved } = mockPlatform();
    const { user } = renderPlatform();

    const form = await screen.findByRole("region", { name: "AI cost rates" });
    const perCall = await within(form).findByLabelText("Per call");
    await waitFor(() => expect(perCall).toHaveValue("0"));
    await user.clear(perCall);
    await user.type(perCall, "two");
    await user.clear(within(form).getByLabelText("Currency"));
    await user.type(within(form).getByLabelText("Currency"), "US");
    await user.click(within(form).getByRole("button", { name: "Save rates" }));

    expect(await within(form).findByText("Enter an amount from 0 to 100,000, like 0.015.")).toBeInTheDocument();
    expect(within(form).getByText("Use a three-letter currency code, like USD or AED.")).toBeInTheDocument();
    expect(perCall).toHaveAttribute("aria-invalid", "true");
    expect(saved).toEqual([]);
  });

  it('no rates shows "Set rates to see an estimate"', async () => {
    mockPlatform({ usage: NO_RATES, rates: { currency: "USD", periods: [] } });
    renderPlatform();

    const table = await screen.findByRole("table", { name: "By organisation, September 2026" });
    expect(screen.getByRole("link", { name: "Set rates to see an estimate" })).toHaveAttribute("href", "#rates");
    const [, acme, , total] = within(table).getAllByRole("row");
    expect(within(acme!).getAllByRole("cell").at(-1)).toHaveTextContent("—");
    expect(within(total!).getAllByRole("cell").at(-1)).toHaveTextContent("—");
    expect(screen.queryByText(/^Estimated at/)).not.toBeInTheDocument();
    const form = screen.getByRole("region", { name: "AI cost rates" });
    await waitFor(() => expect(within(form).getByLabelText("Currency")).toHaveValue("USD"));
    expect(within(form).getByLabelText("Per minute")).toHaveValue("");
  });

  it("says so when there are no organisations yet", async () => {
    mockPlatform({ usage: { ...SEPTEMBER, rows: [], totals: { calls: 0, minutes: 0, estimated_cost: 0 } } });
    renderPlatform();

    expect(await screen.findByText("No organisations yet.")).toBeInTheDocument();
  });
});
