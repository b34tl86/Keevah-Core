import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { createQueryClient } from "@/lib/query-client";
import { server } from "@/test/msw";
import type { BoardRow } from "@/features/board/api";
import { withCaps } from "@/test/caps";
import { makeCallLog, makeMe, renderRoutes } from "@/test/render";
import { resetWidth, setWidth } from "@/test/width";
import type { CallLog, Setup } from "@/types/api";
import { dashboardKeys, type DashboardData, type Message, type StatusPanel, type Totals } from "./api";
import { LiveCallsProvider } from "@/features/live/LiveCallsProvider";
import { DashboardPage } from "./DashboardPage";

const page = (
  <LiveCallsProvider>
    <DashboardPage />
  </LiveCallsProvider>
);

/** A live-calls stream that connects with `calls` on the line, and can end one of them. */
function stream(calls: object[] = []) {
  const ended: ((e: MessageEvent) => void)[] = [];
  class Source {
    addEventListener(type: string, fn: (e: MessageEvent) => void) {
      if (type === "snapshot") setTimeout(() => fn(new MessageEvent("snapshot", { data: JSON.stringify({ calls }) })), 0);
      if (type === "call_ended") ended.push(fn);
    }
    close() {}
  }
  vi.stubGlobal("EventSource", Source);
  return {
    end: (uuid: string) =>
      act(() => ended.forEach((fn) => fn(new MessageEvent("call_ended", { data: JSON.stringify({ call_uuid: uuid }) })))),
  };
}

beforeEach(() => stream());
afterEach(() => vi.unstubAllGlobals());

const totals = (calls: number): Totals => ({
  calls,
  handled: calls,
  abandoned: 0,
  seconds: calls * 60,
  average_seconds: calls ? 60 : 0,
});

const row = (overrides: Partial<BoardRow> = {}): BoardRow => ({
  id: 7, name: "Acme Corp", is_active: true, receptionist_name: "Sarah", ai_voice: "Kore", time_zone: "Asia/Dubai",
  open: true, hours_set: true, reopens: null, hours_today: [["09:00", "18:00"]], calls_today: 42,
  call_times_today: ["2026-10-24T06:00:00"], last_call_at: "2026-10-24T06:00:00", live_calls: 0,
  ai_problems_24h: 0, failed_emails_24h: 0, ...overrides,
});

function makeData(rows: BoardRow[] = [row()], overrides: Partial<DashboardData> = {}): DashboardData {
  return {
    stats: {
      granularity: "hour",
      first_day: "2026-10-25",
      last_day: "2026-10-25",
      days: 1,
      includes_today: true,
      totals: totals(rows.reduce((sum, r) => sum + r.calls_today, 0)),
      previous: totals(40),
      change: { calls: 0.05, handled: 0.05, abandoned: null, seconds: 0.05, average_seconds: 0 },
      outcomes: { completed: 30, transferred: 8, voicemail: 4, abandoned: 0 },
      buckets: [
        {
          index: 9,
          label: "09",
          counts: Object.fromEntries(rows.map((r) => [String(r.id), r.calls_today])),
          ...totals(rows.reduce((sum, r) => sum + r.calls_today, 0)),
        },
      ],
      organisations: rows.map((r) => ({ tenant_id: r.id, totals: totals(r.calls_today), after_hours: null, messages: 0 })),
      by_weekday_hour: [],
      intents: {},
      departments: {},
      people: { "John Smith": 2 },
    },
    board: rows,
    live_calls: 0,
    server_status_visible: false,
    ...overrides,
  };
}

const statusPanel = (detail: string | null): StatusPanel => ({
  checked_at: "2026-10-25T06:00:00",
  items: [
    { name: "telephony", label: "Telephony service", status: "ok", detail },
    { name: "email", label: "Email notifications", status: "not_configured", detail },
  ],
});

const setupDone: Setup = { items: [], required_done: 6, required_total: 6 };
const setupHalfway: Setup = { items: [], required_done: 4, required_total: 6 };

/** GET /api/tenants/:id/setup answers `setup`; returns the organisation ids asked about. */
function withSetup(setup: Setup) {
  const asked: string[] = [];
  server.use(
    http.get("/api/tenants/:id/setup", ({ params }) => {
      asked.push(String(params.id));
      return HttpResponse.json(setup);
    }),
  );
  return asked;
}

/** Mocks the page's API; returns what each dashboard request asked for, in order. */
function withApi({
  data = makeData(),
  status = statusPanel(null),
  items = [makeCallLog()],
  updates = { available: false, latest: null, scheduled: null, preparing: null, run: null },
}: { data?: DashboardData; status?: StatusPanel; items?: CallLog[]; updates?: Record<string, unknown> } = {}) {
  const asked: URLSearchParams[] = [];
  server.use(
    // Super admins see a line when a newer release is out (System health → Updates).
    http.get("/api/system/updates", () => HttpResponse.json(updates)),
    http.get("/api/system/updates/backup-plan", () =>
      HttpResponse.json({ configured: true, location: "the backup folder /b", free_bytes: null, needed_bytes: null, enough: true, warning: null, last_backup_at: null, has_key: true, kept: 0, kept_max: 10 }),
    ),
    http.get("/api/dashboard", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json(data);
    }),
    http.get("/api/dashboard/status", () => HttpResponse.json(status)),
    // Set up already, so the setup banner stays out of the way unless a test asks for it.
    http.get("/api/tenants/:id/setup", () => HttpResponse.json(setupDone)),
    http.get("/api/call-logs", ({ request }) => {
      const url = new URL(request.url);
      return HttpResponse.json({ items, total: items.length, page: 1, page_size: Number(url.searchParams.get("page_size")) });
    }),
  );
  withMessages();
  return asked;
}

const message = (overrides: Partial<Message> = {}): Message => ({
  id: 11,
  tenant_id: 7,
  caller_id: "+971501234567",
  caller_name: "Alice Wong",
  caller_company: "Wong Trading",
  callback_number: "+971 50 412 8890",
  voicemail_message: "Invoice 4471 was charged twice.\nPlease call before Tuesday.",
  started_at: "2026-10-20T12:40:00",
  ...overrides,
});

/**
 * Mocks the messages to return (`waiting` in all, the newest of them listed) and marking one returned, which
 * takes it off the list. Returns what each list request asked for and the ids marked returned.
 */
function withMessages(messages: Message[] = [], waiting = messages.length) {
  const asked: URLSearchParams[] = [];
  const returned: number[] = [];
  let listed = [...messages];
  let total = waiting;
  server.use(
    http.get("/api/call-logs/messages", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json({ items: listed, total });
    }),
    http.post("/api/call-logs/:id/returned", ({ params }) => {
      returned.push(Number(params.id));
      listed = listed.filter((m) => m.id !== Number(params.id));
      total -= 1;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return { asked, returned };
}

/** A week's numbers, so the sections that need several days (busiest times) are there too. */
function makeWeek(overrides: Partial<DashboardData> = {}): DashboardData {
  const data = makeData([row()], overrides);
  data.stats = {
    ...data.stats,
    granularity: "day",
    first_day: "2026-10-19",
    last_day: "2026-10-25",
    days: 7,
    buckets: Array.from({ length: 7 }, (_, day) => ({
      index: day, label: `2026-10-${19 + day}`, counts: { "7": 6 }, ...totals(6),
    })),
    by_weekday_hour: Array.from({ length: 7 }, (_, day) => Array.from({ length: 24 }, (_, h) => (h === 10 ? day + 1 : 0))),
    intents: { sales: 3, billing_inquiry: 5 },
    departments: { billing: 2 },
  };
  return data;
}

/** Each of `regions` comes after the one before it in the page. */
function expectInOrder(regions: HTMLElement[]) {
  regions.slice(1).forEach((region, i) => {
    expect(regions[i]!.compareDocumentPosition(region) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
}

const routes = [
  { path: "/", element: page },
  { path: "/organisations/:tenantId", element: page },
  { path: "/call-logs/:id", element: <p>Call detail</p> },
  { path: "/call-logs", element: <p>All logs</p> },
];
const superMe = makeMe("super_admin");

describe("DashboardPage: the group", () => {
  it("the super admin sees the group dashboard with server status and the organisation table", async () => {
    withApi({
      data: makeData([row(), row({ id: 8, name: "Wayne Trading", calls_today: 3 })], { server_status_visible: true }),
      status: statusPanel("Answering on 127.0.0.1:4573"),
    });
    renderRoutes(routes, { path: "/", me: superMe });
    expect(screen.getByRole("heading", { level: 1, name: "Group dashboard" })).toBeInTheDocument();
    expect(await screen.findByText("2 organisations · Today")).toBeInTheDocument();
    const status = await screen.findByRole("region", { name: "Server status" });
    expect(within(status).getByRole("link", { name: /System health/ })).toHaveAttribute("href", "/system");
    const table = screen.getByRole("table", { name: "By organisation" });
    expect(within(table).getAllByRole("link").map((l) => l.textContent)).toEqual(["Acme Corp", "Wayne Trading"]);
    expect(screen.getByRole("group", { name: "Calls received" })).toHaveTextContent("45");
    expect(screen.getByRole("link", { name: "New organisation" })).toHaveAttribute("href", "/settings/organisations");
    expect(screen.queryByRole("region", { name: "Recent calls" })).not.toBeInTheDocument();
  });

  it("on phones the header's controls are two rows of full-size tap targets", async () => {
    withApi();
    renderRoutes(routes, { path: "/", me: superMe });
    await screen.findByRole("table", { name: "By organisation" });
    // Row one: the quick dates across the width. Row two: the calendar and the page's action, side by side.
    const quick = screen.getByRole("group", { name: "Quick dates" });
    expect(quick).toHaveClass("basis-full");
    for (const button of within(quick).getAllByRole("button")) expect(button).toHaveClass("min-h-11", "flex-1");
    for (const control of [screen.getByRole("button", { name: "Choose dates" }), screen.getByRole("link", { name: "New organisation" })]) {
      expect(control).toHaveClass("h-11", "flex-1");
    }
  });

  it("puts server status at the bottom, after the numbers and the table", async () => {
    withApi({ data: makeData([row()], { server_status_visible: true }) });
    renderRoutes(routes, { path: "/", me: superMe });
    const status = await screen.findByRole("region", { name: "Server status" });
    const outcomes = screen.getByRole("region", { name: "How calls ended" });
    const numbers = screen.getByRole("region", { name: "Headline numbers" });
    expect(numbers.compareDocumentPosition(status) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(outcomes.compareDocumentPosition(status) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("opens an organisation from its row", async () => {
    withApi();
    const { user, router } = renderRoutes(routes, { path: "/", me: superMe });
    const table = await screen.findByRole("table", { name: "By organisation" });
    await user.click(within(table).getByRole("link", { name: "Acme Corp" }));
    expect(router.state.location.pathname).toBe("/organisations/7");
  });

  it("keeps the chosen dates when opening an organisation, and on the way back", async () => {
    withApi();
    const { user, router } = renderRoutes(routes, { path: "/?range=7d", me: superMe });
    const table = await screen.findByRole("table", { name: "By organisation" });
    await user.click(within(table).getByRole("link", { name: "Acme Corp" }));
    expect(router.state.location.search).toBe("?range=7d");
    expect(await screen.findByRole("link", { name: "Group dashboard" })).toHaveAttribute("href", "/?range=7d");
  });

  it("points to adding the first organisation when there are none", async () => {
    withApi({ data: makeData([]) });
    renderRoutes(routes, { path: "/", me: superMe });
    expect(await screen.findByText("No organisations yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add an organisation" })).toHaveAttribute("href", "/settings/organisations");
  });

  it("the description says when it was updated", async () => {
    withApi();
    renderRoutes(routes, { path: "/", me: superMe });
    const updated = await screen.findByText(/^updated \d+ s ago$/);
    expect(updated.closest("p")).toHaveTextContent(/^1 organisation · Today · updated \d+ s ago$/);
  });

  it("phones show no Live calls card", async () => {
    const width = window.innerWidth;
    try {
      withApi();
      window.innerWidth = 375;
      const { unmount } = renderRoutes(routes, { path: "/", me: superMe });
      // On phones the organisations are rows, not a table.
      await waitFor(() => expect(screen.queryByRole("table", { name: "By organisation" })).not.toBeInTheDocument());
      expect(await screen.findByRole("list", { name: "By organisation" })).toBeInTheDocument();
      expect(screen.queryByRole("region", { name: /Live calls/ })).not.toBeInTheDocument();
      unmount();
      window.innerWidth = 1280;
      renderRoutes(routes, { path: "/", me: superMe });
      await screen.findByRole("table", { name: "By organisation" });
      expect(screen.getByRole("region", { name: /Live calls/ })).toBeInTheDocument();
    } finally {
      window.innerWidth = width;
    }
  });

  it("sections come in the approved order", async () => {
    withApi({ data: makeWeek({ server_status_visible: true }) });
    renderRoutes(routes, { path: "/?range=7d", me: superMe });
    const status = await screen.findByRole("region", { name: "Server status" });
    expectInOrder([
      // Live calls come first in the document; from 768px md:order-last shows them after the tiles. Phones leave them to the strip.
      screen.getByRole("region", { name: /Live calls/ }),
      screen.getByRole("region", { name: "Headline numbers" }),
      screen.getByRole("region", { name: /^Calls per day/ }),
      screen.getByRole("region", { name: "By organisation" }),
      screen.getByRole("region", { name: "Busiest times" }),
      screen.getByRole("region", { name: "What callers wanted" }),
      screen.getByRole("region", { name: "How calls ended" }),
      screen.getByRole("region", { name: "Put through" }),
      status,
    ]);
    expect(screen.getByRole("region", { name: "Busiest times" })).toHaveTextContent("each organisation on its own clock");
  });

  it("a single date has no busiest times, and what callers wanted joins how calls ended", async () => {
    withApi({ data: makeData([row()], { server_status_visible: true }) });
    renderRoutes(routes, { path: "/", me: superMe });
    await screen.findByRole("region", { name: "Server status" });
    expect(screen.queryByRole("region", { name: "Busiest times" })).not.toBeInTheDocument();
    const wanted = screen.getByRole("region", { name: "What callers wanted" });
    const outcomes = screen.getByRole("region", { name: "How calls ended" });
    const putThrough = screen.getByRole("region", { name: "Put through" });
    expectInOrder([screen.getByRole("region", { name: "By organisation" }), wanted, outcomes, putThrough]);
    // One row of three from 1280px, rather than a lone list beside a gap; departments and people share one column.
    expect(wanted.parentElement).toBe(outcomes.parentElement);
    expect(wanted.parentElement).toBe(putThrough.parentElement);
  });

  it("the group view has no messages section", async () => {
    withApi();
    const messages = withMessages([message()]);
    renderRoutes(routes, { path: "/", me: superMe });
    await screen.findByRole("table", { name: "By organisation" });
    expect(screen.queryByRole("region", { name: "Messages to return" })).not.toBeInTheDocument();
    expect(messages.asked).toHaveLength(0);
  });

  it("names each live call's organisation", async () => {
    stream([{ call_uuid: "u1", tenant_id: 8, caller_name: "Bob Builder", status: "in_progress" }]);
    withApi({ data: makeData([row(), row({ id: 8, name: "Wayne Trading" })]) });
    renderRoutes(routes, { path: "/", me: superMe });
    const live = screen.getByRole("region", { name: /Live calls/ });
    expect(await within(live).findByText("Bob Builder")).toBeInTheDocument();
    expect(within(live).getByText("Wayne Trading")).toBeInTheDocument();
  });
});

describe("DashboardPage: one organisation", () => {
  it("leads with the organisation's own band: who answers, open or closed, today's strip", async () => {
    withApi();
    renderRoutes(routes, { path: "/" });
    const today = await screen.findByRole("region", { name: "Today" });
    expect(within(today).getByText("Sarah answers · Kore voice · Dubai")).toBeInTheDocument();
    expect(within(today).getByText("Open")).toBeInTheDocument();
    expect(within(today).getByRole("img", { name: "Open 09:00 to 18:00; 1 call today" })).toBeInTheDocument();
    expect(document.title).toMatch(/^Acme Corp/);
  });

  it("client staff see their organisation without the table or server status", async () => {
    const asked = withApi();
    renderRoutes(routes, { path: "/", me: makeMe("viewer") });
    expect(screen.getByRole("heading", { level: 1, name: "Acme Corp" })).toBeInTheDocument();
    expect(await screen.findByRole("group", { name: "Calls received" })).toHaveTextContent("42");
    expect(screen.getByRole("region", { name: "How calls ended" })).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "By organisation" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Server status" })).not.toBeInTheDocument();
    expect(asked[0]?.get("tenant_id")).toBe("7"); // the organisation this tab is using
  });

  it("client staff see server status when it is switched on", async () => {
    withApi({ data: makeData([row()], { server_status_visible: true }) });
    renderRoutes(routes, { path: "/", me: makeMe("admin") });
    const status = await screen.findByRole("region", { name: "Server status" });
    expect(await within(status).findByText(/Calls are being answered/)).toBeInTheDocument();
    expect(within(status).getByText("Working")).toBeInTheDocument();
    expect(within(status).getByText("Not set up")).toBeInTheDocument();
    expect(within(status).queryByRole("link", { name: /System health/ })).not.toBeInTheDocument();
  });

  it("client staff are told above the header when calls aren't being answered, in plain words", async () => {
    const down: StatusPanel = {
      ...statusPanel(null),
      items: [{ name: "telephony", label: "Telephony service", status: "error", detail: null }],
    };
    withApi({ data: makeData([row()], { server_status_visible: true }), status: down });
    renderRoutes(routes, { path: "/", me: makeMe("admin") });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Calls aren't being answered");
    expect(within(alert).queryByRole("link")).not.toBeInTheDocument();
    const title = screen.getByRole("heading", { level: 1, name: "Acme Corp" });
    expect(alert.compareDocumentPosition(title) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // The pill beside the title leads to the server status at the bottom.
    expect(screen.getByRole("link", { name: "Calls aren't being answered" })).toHaveAttribute("href", "#server-status");
    expect(screen.getByRole("region", { name: "Server status" })).toHaveAttribute("id", "server-status");
  });

  it("today's tile trends stop at the organisation's current hour", async () => {
    const data = makeData();
    data.stats.buckets = Array.from({ length: 24 }, (_, h) => ({
      index: h, label: String(h).padStart(2, "0"), counts: { "7": 1 }, ...totals(1),
    }));
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date("2026-10-25T06:30:00Z")); // 10:30 in Dubai, Acme Corp's zone
      withApi({ data });
      renderRoutes(routes, { path: "/" });
      const tiles = await screen.findByRole("region", { name: "Headline numbers" });
      const lines = [...tiles.querySelectorAll("polyline")];
      expect(lines).toHaveLength(5);
      for (const line of lines) expect(line.getAttribute("points")!.split(" ")).toHaveLength(11);
    } finally {
      vi.useRealTimers();
    }
  });

  it("busiest times stops today's row at the current hour, for one organisation and for the group", async () => {
    // makeWeek ends today, Sunday 25 October, which falls once in the dates.
    const notYet = (busiest: HTMLElement) => within(busiest).getAllByTitle(/^Sunday \d\d:00: not yet$/);
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date("2026-10-25T06:30:00Z")); // 10:30 in Dubai, Acme Corp's zone
      withApi({ data: makeWeek() });
      withMessages([]);
      const one = renderRoutes(routes, { path: "/?range=7d" });
      expect(notYet(await screen.findByRole("region", { name: "Busiest times" }))).toHaveLength(13); // 11:00 on
      one.unmount();

      renderRoutes(routes, { path: "/?range=7d", me: superMe });
      expect(notYet(await screen.findByRole("region", { name: "Busiest times" }))).toHaveLength(13);
    } finally {
      vi.useRealTimers();
    }
  });

  it("the live calls card leads with the count", async () => {
    stream([
      { call_uuid: "u1", tenant_id: 7, caller_name: "Alice Wong", status: "in_progress" },
      { call_uuid: "u2", tenant_id: 7, caller_name: "Bob Builder", status: "in_progress" },
    ]);
    withApi();
    renderRoutes(routes, { path: "/" });
    const live = screen.getByRole("region", { name: /Live calls/ });
    const first = await within(live).findByText("Alice Wong");
    expect(live).toHaveTextContent("2 on the line now");
    const countLine = within(live).getByText(/on the line now/);
    expect(countLine.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByRole("group", { name: "On the line now" })).not.toBeInTheDocument();
  });

  it("a super admin opening one organisation sees only its live calls, and a way back to the group", async () => {
    stream([
      { call_uuid: "u1", tenant_id: 7, caller_name: "Alice Wong", status: "in_progress" },
      { call_uuid: "u2", tenant_id: 8, caller_name: "Bob Builder", status: "in_progress" },
    ]);
    const asked = withApi();
    renderRoutes(routes, { path: "/organisations/7", me: superMe });
    expect(await screen.findByRole("heading", { level: 1, name: "Acme Corp" })).toBeInTheDocument();
    const live = screen.getByRole("region", { name: /Live calls/ });
    expect(await within(live).findByText("Alice Wong")).toBeInTheDocument();
    expect(within(live).queryByText("Bob Builder")).not.toBeInTheDocument();
    expect(asked[0]?.get("tenant_id")).toBe("7");
    expect(screen.getByRole("link", { name: "Group dashboard" })).toHaveAttribute("href", "/");
    expect(screen.queryByRole("table", { name: "By organisation" })).not.toBeInTheDocument();
  });

  it("lists recent calls, each linking to its detail", async () => {
    withApi({ items: [makeCallLog({ id: 9, caller_name: "Alice Wong", disposition: "voicemail" })] });
    const { user, router } = renderRoutes(routes, { path: "/" });
    const recent = await screen.findByRole("region", { name: /Recent calls/ });
    const link = await within(recent).findByRole("link", { name: "Alice Wong" });
    expect(within(recent).getByText("Message taken")).toBeInTheDocument();
    await user.click(link);
    expect(router.state.location.pathname).toBe("/call-logs/9");
  });

  it("marks a test call in recent calls with a Test badge", async () => {
    withApi({
      items: [
        makeCallLog({ id: 9, caller_name: "Alice Wong" }),
        makeCallLog({ id: 10, caller_name: "Keevah test call", is_test: true }),
      ],
    });
    renderRoutes(routes, { path: "/" });
    const recent = await screen.findByRole("region", { name: /Recent calls/ });
    const testRow = (await within(recent).findByRole("link", { name: "Keevah test call" })).closest("tr")!;
    const realRow = within(recent).getByRole("link", { name: "Alice Wong" }).closest("tr")!;
    expect(within(testRow).getByText("Test")).toBeInTheDocument();
    expect(within(realRow).queryByText("Test")).not.toBeInTheDocument();
  });

  it("renders caller-supplied text as text", async () => {
    withApi({ items: [makeCallLog({ caller_name: "<script>alert(1)</script>" })] });
    renderRoutes(routes, { path: "/" });
    expect(await screen.findByText("<script>alert(1)</script>")).toBeInTheDocument();
    expect(document.querySelector("script")).toBeNull();
  });

  it("shows an empty state, pointing admins at the PBX settings", async () => {
    withApi({ items: [] });
    renderRoutes(routes, { path: "/", me: makeMe("admin") });
    expect(await screen.findByText("No calls yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Check the PBX connection" })).toHaveAttribute("href", "/settings/phone-system#pbx");
    expect(screen.getByText("No calls in progress.")).toBeInTheDocument();
  });

  it("live calls name the reason in the dashboard's words and group the caller's number", async () => {
    stream([{ call_uuid: "u1", tenant_id: 7, caller_id: "+971505550101", intent: "billing_inquiry", status: "in_progress" }]);
    withApi({ items: [] });
    const { user } = renderRoutes(routes, { path: "/" });
    const live = screen.getByRole("region", { name: /Live calls/ });
    const caller = await within(live).findByText("+971 50 555 0101");
    expect(within(live).getByText("Billing question")).toBeInTheDocument();
    expect(live).not.toHaveTextContent("Billing inquiry");

    await user.click(caller);
    const dialog = await screen.findByRole("dialog", { name: "+971 50 555 0101" });
    expect(within(dialog).getByText("Reason for calling").nextElementSibling).toHaveTextContent(/^Billing question$/);
    expect(within(dialog).getByText("Caller number").nextElementSibling).toHaveTextContent(/^\+971 50 555 0101$/);
  });

  it("live calls show the caller ID received and who it was recognised as", async () => {
    stream([
      { call_uuid: "u1", tenant_id: 7, caller_id: "sip:1023@pbx", caller_id_name: "John Smith", status: "in_progress",
        staff_match: "recognised", staff_match_names: ["John Smith"], staff_match_rule: "extension" },
      { call_uuid: "u2", tenant_id: 7, caller_id: "+971505550101", status: "in_progress", staff_match: "not_recognised" },
    ]);
    withApi({ items: [] });
    const { user } = renderRoutes(routes, { path: "/" });
    const live = screen.getByRole("region", { name: /Live calls/ });
    const colleague = await within(live).findByText("Recognised as John Smith");
    // An outside caller's card says nothing about staff; its details do.
    expect(within(live).queryByText("Not recognised")).not.toBeInTheDocument();

    await user.click(colleague);
    let dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Caller ID received").nextElementSibling).toHaveTextContent(/^sip:1023@pbx \(John Smith\)$/);
    expect(within(dialog).getByText("Staff").nextElementSibling).toHaveTextContent(/^Recognised as John Smith$/);
    await user.keyboard("{Escape}");

    await user.click(await within(live).findByText("+971 50 555 0101"));
    dialog = await screen.findByRole("dialog", { name: "+971 50 555 0101" });
    expect(within(dialog).getByText("Caller ID received").nextElementSibling).toHaveTextContent(/^\+971505550101$/);
    expect(within(dialog).getByText("Staff").nextElementSibling).toHaveTextContent(/^Not recognised$/);
  });

  it("recent calls give the reason in the dashboard's words and the number grouped", async () => {
    withApi({
      items: [
        makeCallLog({ id: 9, caller_name: null, caller_company: null, caller_id: "+971505550101", intent_detected: "billing_inquiry" }),
      ],
    });
    renderRoutes(routes, { path: "/" });
    const recent = await screen.findByRole("region", { name: /Recent calls/ });
    expect(await within(recent).findByRole("link", { name: "+971 50 555 0101" })).toBeInTheDocument();
    expect(within(recent).getByText("Billing question")).toBeInTheDocument();
  });

  it("gracefully transitions ending calls to a summarizing state", async () => {
    const live = stream([{ call_uuid: "uuid-1", tenant_id: 7, caller_name: "Bob Builder", caller_id: "+15550100", status: "in_progress" }]);
    withApi({ items: [] });
    const { user } = renderRoutes(routes, { path: "/" });
    expect(await screen.findByText("Bob Builder")).toBeInTheDocument();

    await user.click(screen.getByText("Bob Builder"));
    expect(screen.getByText("Call in progress. Details fill in as the receptionist learns them.")).toBeInTheDocument();

    // The call ends while the dialog is open: it stays open and shows the summarizing state.
    live.end("uuid-1");
    expect(screen.getByText("Call ended. Details gathered by the receptionist are preserved below.")).toBeInTheDocument();
    expect(screen.getByText("Call ended")).toBeInTheDocument();
    expect(screen.getByText(/The AI receptionist is generating the call transcript/)).toBeInTheDocument();
  });

  it("a call ending refreshes the numbers, and again once its record is saved", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const live = stream([{ call_uuid: "uuid-1", tenant_id: 7, caller_name: "Bob Builder", status: "in_progress" }]);
      const asked = withApi();
      renderRoutes(routes, { path: "/" });
      expect(await screen.findByText("Bob Builder")).toBeInTheDocument();
      await waitFor(() => expect(asked).toHaveLength(1));
      live.end("uuid-1");
      await waitFor(() => expect(asked).toHaveLength(2));
      // The record (and so the tally) is posted a few seconds after hang-up, once the summary is written.
      await act(() => vi.advanceTimersByTimeAsync(5_000));
      await waitFor(() => expect(asked).toHaveLength(3));
    } finally {
      vi.useRealTimers();
    }
  });

  it("a call ending refreshes once, not once for the provider and again for the page", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const live = stream([{ call_uuid: "uuid-1", tenant_id: 7, caller_name: "Bob Builder", status: "in_progress" }]);
      withApi();
      const { queryClient } = renderRoutes(routes, { path: "/" });
      expect(await screen.findByText("Bob Builder")).toBeInTheDocument();
      const invalidate = vi.spyOn(queryClient, "invalidateQueries");
      const dashboardRefreshes = () => invalidate.mock.calls.filter(([f]) => f?.queryKey === dashboardKeys.all).length;
      live.end("uuid-1");
      expect(dashboardRefreshes()).toBe(1);
      await act(() => vi.advanceTimersByTimeAsync(5_000));
      expect(dashboardRefreshes()).toBe(2);
      await act(() => vi.advanceTimersByTimeAsync(20_000));
      expect(dashboardRefreshes()).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("a super admin's view of one organisation leaves out another's ending call", async () => {
    const live = stream([
      { call_uuid: "u1", tenant_id: 7, caller_name: "Alice Wong", status: "in_progress" },
      { call_uuid: "u2", tenant_id: 8, caller_name: "Bob Builder", status: "in_progress" },
    ]);
    withApi({ items: [] });
    renderRoutes(routes, { path: "/organisations/7", me: superMe });
    const calls = screen.getByRole("region", { name: /Live calls/ });
    expect(await within(calls).findByText("Alice Wong")).toBeInTheDocument();
    live.end("u2");
    expect(within(calls).queryByText("Bob Builder")).not.toBeInTheDocument();
    expect(within(calls).queryByText("Summarising…")).not.toBeInTheDocument();
  });

  it("puts how calls ended before recent calls, so phones reach it before the long list", async () => {
    withApi();
    renderRoutes(routes, { path: "/" });
    const outcomes = await screen.findByRole("region", { name: "How calls ended" });
    const recent = screen.getByRole("region", { name: /Recent calls/ });
    expect(outcomes.compareDocumentPosition(recent) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("one organisation's sections come in the approved order", async () => {
    withApi({ data: makeWeek({ server_status_visible: true }) });
    withMessages([message()]);
    renderRoutes(routes, { path: "/", me: makeMe("admin") });
    const status = await screen.findByRole("region", { name: "Server status" });
    expectInOrder([
      screen.getByRole("region", { name: "Today" }),
      screen.getByRole("region", { name: /Live calls/ }),
      screen.getByRole("region", { name: "Headline numbers" }),
      screen.getByRole("region", { name: /^Calls per day/ }),
      screen.getByRole("region", { name: "Messages to return" }),
      screen.getByRole("region", { name: "What callers wanted" }),
      screen.getByRole("region", { name: "How calls ended" }),
      screen.getByRole("region", { name: "Put through" }),
      screen.getByRole("region", { name: /Recent calls/ }),
      screen.getByRole("region", { name: "Busiest times" }),
      status,
    ]);
    // On the organisation's own clock.
    expect(screen.getByRole("region", { name: "Busiest times" })).toHaveTextContent("Dubai time");
  });

  it("an admin sees messages to return and can mark one returned", async () => {
    withApi();
    const messages = withMessages(
      [
        message(),
        message({
          id: 12, caller_name: null, caller_company: null, caller_id: "+97143382017", callback_number: null,
          voicemail_message: "Asked for a quote for 40 units.", started_at: "2026-10-19T09:05:00",
        }),
      ],
      4,
    );
    const { user } = renderRoutes(routes, { path: "/", me: makeMe("admin") });
    const section = await screen.findByRole("region", { name: "Messages to return" });
    const list = await within(section).findByRole("list");
    const [first, second] = within(list).getAllByRole("listitem");

    // Who, from where, when (on the organisation's clock), the first line of what they said, and a number to ring.
    expect(within(first!).getByRole("link", { name: "Alice Wong" })).toHaveAttribute("href", "/call-logs/11");
    expect(first).toHaveTextContent("Alice Wong · Wong Trading · Tue 20 Oct 16:40");
    expect(first).toHaveTextContent("Invoice 4471 was charged twice.");
    expect(first).not.toHaveTextContent("Please call before Tuesday");
    expect(within(first!).getByRole("link", { name: "Call +971 50 412 8890" })).toHaveAttribute("href", "tel:+971504128890");
    // No name: the number stands in, grouped, and it is the number to ring back.
    expect(within(second!).getByRole("link", { name: "+971 4 338 2017" })).toHaveAttribute("href", "/call-logs/12");
    expect(within(second!).getByRole("link", { name: "Call +971 4 338 2017" })).toHaveAttribute("href", "tel:+97143382017");

    expect(within(section).getByText("4 waiting")).toBeInTheDocument();
    expect(section).toHaveTextContent("2 more waiting");
    expect(within(section).getByRole("link", { name: "All messages" })).toHaveAttribute(
      "href",
      "/call-logs?disposition=voicemail",
    );
    expect(messages.asked[0]?.get("limit")).toBe("5");
    expect(messages.asked[0]?.get("tenant_id")).toBe("7");

    const asked = messages.asked.length;
    await user.click(within(first!).getByRole("button", { name: "Mark as returned" }));
    await waitFor(() => expect(within(section).queryByText("Alice Wong")).not.toBeInTheDocument());
    expect(messages.returned).toEqual([11]);
    expect(messages.asked.length).toBeGreaterThan(asked);
    expect(within(section).getByText("3 waiting")).toBeInTheDocument();
    expect(within(section).getByRole("link", { name: "+971 4 338 2017" })).toBeInTheDocument();
  });

  it("marking a message returned keeps focus in the list", async () => {
    withApi();
    withMessages([message(), message({ id: 12, caller_name: "Bob Builder" })]);
    const { user } = renderRoutes(routes, { path: "/", me: makeMe("admin") });
    const section = await screen.findByRole("region", { name: "Messages to return" });
    await within(section).findByRole("link", { name: "Bob Builder" });

    // The row goes; focus moves to the one that took its place, ready for the next.
    await user.click(within(section).getAllByRole("button", { name: "Mark as returned" })[0]!);
    await waitFor(() => expect(within(section).queryByText("Alice Wong")).not.toBeInTheDocument());
    const next = within(section).getByRole("button", { name: "Mark as returned" });
    expect(next).toHaveAccessibleDescription("Bob Builder");
    await waitFor(() => expect(next).toHaveFocus());

    // The last one goes: focus rests on the list, not the page.
    await user.click(next);
    await within(section).findByText(/^Nothing waiting/);
    await waitFor(() => expect(within(section).getByRole("group", { name: "Messages to return" })).toHaveFocus());
  });

  it("someone without calls.mark_returned sees the messages without the button", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(new Date("2026-10-25T08:00:00Z")); // 12:00 in Dubai
      withApi();
      withMessages([
        message({ started_at: "2026-10-25T06:00:00" }),
        // Words, not a number: shown as given, with nothing to dial.
        message({ id: 12, caller_name: "Bob Builder", callback_number: "ask for Sam, after 5 #2", started_at: "2026-10-25T05:00:00" }),
      ]);
      renderRoutes(routes, { path: "/", me: withCaps(makeMe("staff"), { remove: ["calls.mark_returned"] }) });
      const section = await screen.findByRole("region", { name: "Messages to return" });
      const [item, words] = await within(section).findAllByRole("listitem");
      expect(item).toHaveTextContent("Alice Wong · Wong Trading · today 10:00");
      expect(within(item!).getByRole("link", { name: "Call +971 50 412 8890" })).toBeInTheDocument();
      expect(within(words!).getByText("ask for Sam, after 5 #2")).toBeInTheDocument();
      expect(within(words!).queryByRole("link", { name: /^Call/ })).not.toBeInTheDocument();
      expect(within(section).queryByRole("button", { name: "Mark as returned" })).not.toBeInTheDocument();
      expect(section).not.toHaveTextContent("more waiting");
    } finally {
      vi.useRealTimers();
    }
  });

  it("says when no messages are waiting", async () => {
    withApi();
    renderRoutes(routes, { path: "/", me: makeMe("admin") });
    const section = await screen.findByRole("region", { name: "Messages to return" });
    expect(
      await within(section).findByText(
        "Nothing waiting. Messages callers leave appear here until someone returns them.",
      ),
    ).toBeInTheDocument();
    expect(within(section).getByRole("link", { name: "All messages" })).toBeInTheDocument();
  });

  it("a super admin's view of one organisation lists only its messages", async () => {
    withApi();
    const messages = withMessages([message()]);
    renderRoutes(routes, { path: "/organisations/7", me: superMe });
    const section = await screen.findByRole("region", { name: "Messages to return" });
    expect(await within(section).findByRole("button", { name: "Mark as returned" })).toBeInTheDocument();
    expect(messages.asked[0]?.get("tenant_id")).toBe("7");
    expect(within(section).getByRole("link", { name: "All messages" })).toHaveAttribute(
      "href",
      "/call-logs?disposition=voicemail&tenant_id=7",
    );
  });
});

describe("DashboardPage: dates", () => {
  it("asks for today by default", async () => {
    const asked = withApi();
    renderRoutes(routes, { path: "/" });
    await waitFor(() => expect(asked[0]?.get("range")).toBe("today"));
  });

  it("choosing 7 days puts it in the address and asks the API for it", async () => {
    const asked = withApi();
    const { user, router } = renderRoutes(routes, { path: "/" });
    await screen.findByRole("group", { name: "Calls received" });
    await user.click(screen.getByRole("button", { name: "7 days" }));
    expect(router.state.location.search).toContain("range=7d");
    await waitFor(() => expect(asked.at(-1)?.get("range")).toBe("7d"));
    expect(screen.getByText("Last 7 days")).toBeInTheDocument();
  });

  it("a bad address falls back to today", async () => {
    const asked = withApi();
    renderRoutes(routes, { path: "/?from=x&to=y" });
    await waitFor(() => expect(asked[0]?.get("range")).toBe("today"));
    expect(asked[0]?.get("from")).toBeNull();
  });
});

describe("DashboardPage: the setup banner", () => {
  const banner = /^Finish setting up Keevah/;

  it('banner shows "Finish setting up Keevah: 4 of 6 done" for admins until complete', async () => {
    withApi();
    const asked = withSetup(setupHalfway);
    const { queryClient } = renderRoutes(routes, { path: "/", me: makeMe("admin") });

    const link = await screen.findByRole("link", { name: "Finish setting up Keevah: 4 of 6 done" });
    expect(link).toHaveAttribute("href", "/settings/setup");
    expect(asked).toEqual(["7"]);

    withSetup(setupDone);
    await act(() => queryClient.invalidateQueries({ queryKey: ["setup"] }));
    await waitFor(() => expect(screen.queryByRole("link", { name: banner })).not.toBeInTheDocument());
  });

  it("the super admin sees it on an organisation's dashboard, scoped to that organisation", async () => {
    withApi();
    const asked = withSetup(setupHalfway);
    renderRoutes(routes, { path: "/organisations/7", me: superMe });

    expect(await screen.findByRole("link", { name: "Finish setting up Keevah: 4 of 6 done" })).toHaveAttribute(
      "href",
      "/settings/setup?tenant_id=7",
    );
    expect(asked).toEqual(["7"]);
  });

  it("isn't on the group dashboard", async () => {
    withApi();
    const asked = withSetup(setupHalfway);
    renderRoutes(routes, { path: "/", me: superMe });

    await screen.findByText("1 organisation · Today");
    expect(screen.queryByRole("link", { name: banner })).not.toBeInTheDocument();
    expect(asked).toEqual([]);
  });

  it("is up to date when you come back to the dashboard", async () => {
    withApi();
    let setup = setupHalfway;
    server.use(http.get("/api/tenants/:id/setup", () => HttpResponse.json(setup)));
    // The app's own client: everything else stays fresh for 30 s.
    const { router } = renderRoutes(routes, { path: "/", me: makeMe("admin"), queryClient: createQueryClient() });
    await screen.findByRole("link", { name: "Finish setting up Keevah: 4 of 6 done" });

    await act(() => router.navigate("/call-logs"));
    await screen.findByText("All logs");
    setup = { ...setupHalfway, required_done: 5 }; // a step done meanwhile
    await act(() => router.navigate("/"));
    expect(await screen.findByRole("link", { name: "Finish setting up Keevah: 5 of 6 done" })).toBeInTheDocument();
  });

  it("Hide for now puts focus on the page, not nowhere", async () => {
    withApi();
    withSetup(setupHalfway);
    const inShell = [
      {
        path: "/",
        element: (
          <main id="main" tabIndex={-1}>
            {page}
          </main>
        ),
      },
    ];
    const { user } = renderRoutes(inShell, { path: "/", me: makeMe("admin") });

    await user.click(await screen.findByRole("button", { name: "Hide for now" }));
    expect(screen.getByRole("main")).toHaveFocus();
  });

  it("Hide for now hides it for this browser", async () => {
    withApi();
    withSetup(setupHalfway);
    const first = renderRoutes(routes, { path: "/", me: makeMe("admin") });

    await first.user.click(await screen.findByRole("button", { name: "Hide for now" }));
    expect(screen.queryByRole("link", { name: banner })).not.toBeInTheDocument();
    expect(await screen.findByText("Setup reminder hidden in this browser. Setup is always in Settings.")).toBeInTheDocument();
    first.unmount();

    // Still hidden on the next visit in this browser…
    renderRoutes(routes, { path: "/", me: makeMe("admin") });
    await screen.findByRole("group", { name: "Calls received" });
    await waitFor(() => expect(screen.queryByRole("link", { name: banner })).not.toBeInTheDocument());
  });

  it("hiding one organisation's leaves the others'", async () => {
    withApi();
    withSetup(setupHalfway);
    const first = renderRoutes(routes, { path: "/organisations/7", me: superMe });
    await first.user.click(await screen.findByRole("button", { name: "Hide for now" }));
    first.unmount();

    renderRoutes(routes, { path: "/organisations/8", me: superMe });
    expect(await screen.findByRole("link", { name: "Finish setting up Keevah: 4 of 6 done" })).toHaveAttribute(
      "href",
      "/settings/setup?tenant_id=8",
    );
  });

  it("still works, for this visit, when the browser won't keep anything", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("SecurityError");
    });
    withApi();
    withSetup(setupHalfway);
    const { user } = renderRoutes(routes, { path: "/", me: makeMe("admin") });

    await user.click(await screen.findByRole("button", { name: "Hide for now" }));
    expect(screen.queryByRole("link", { name: banner })).not.toBeInTheDocument();
  });

  it("no banner for viewers", async () => {
    withApi();
    const asked = withSetup(setupHalfway);
    renderRoutes(routes, { path: "/", me: makeMe("viewer") });

    await screen.findByRole("group", { name: "Calls received" });
    expect(screen.queryByRole("link", { name: banner })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hide for now" })).not.toBeInTheDocument();
    expect(asked).toEqual([]);
  });
});

describe("DashboardPage: a new release", () => {
  const RELEASE = { available: true, latest: "1.5.0", scheduled: null, preparing: null, run: null };

  it("tells a super admin a newer release is out, with a way to System health", async () => {
    withApi({ updates: RELEASE });
    renderRoutes(routes, { path: "/", me: superMe });
    expect(await screen.findByText("Keevah 1.5.0 is available.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See what's new" })).toHaveAttribute("href", "/system#updates");
  });

  it("See what's new opens the release notes, with Update now and Schedule", async () => {
    withApi({
      updates: {
        ...RELEASE,
        installed: "1.4.0",
        latest: "1.6.0",
        live_calls: 0,
        backups: true,
        notes: [
          { version: "1.6.0", date: "2026-12-01", body: "- **Calls** no longer drop." },
          { version: "1.5.0", date: "2026-11-20", body: "Updates from the dashboard." },
        ],
      },
    });
    const { user } = renderRoutes(routes, { path: "/", me: superMe });
    const open = await screen.findByRole("button", { name: "See what's new" });
    await user.click(open);
    const dialog = await screen.findByRole("dialog", { name: "What's new in Keevah 1.6.0" });
    expect(within(dialog).getAllByRole("article").map((a) => a.getAttribute("aria-label"))).toEqual(["Keevah 1.6.0", "Keevah 1.5.0"]);
    expect(within(dialog).getByRole("button", { name: "Schedule" })).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Update now" }));
    const confirm = await screen.findByRole("dialog", { name: "Update to Keevah 1.6.0 now?" });
    await user.click(within(confirm).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /now\?$/ })).not.toBeInTheDocument());

    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(open).toHaveFocus());
  });

  it("says when one is scheduled", async () => {
    withApi({ updates: { ...RELEASE, scheduled: { at: "2026-11-06T22:00:00", version: "1.5.0", by: "Sam" } } });
    renderRoutes(routes, { path: "/", me: superMe });
    expect(await screen.findByText(/^Keevah 1\.5\.0 will be installed on /)).toBeInTheDocument();
  });

  it("never asks for an organisation's own staff", async () => {
    let asked = false;
    withApi();
    server.use(
      http.get("/api/system/updates", () => {
        asked = true;
        return HttpResponse.json(RELEASE);
      }),
    );
    renderRoutes(routes, { path: "/", me: makeMe("admin") });
    await screen.findByRole("region", { name: "Headline numbers" });
    expect(asked).toBe(false);
    expect(screen.queryByText(/is available/)).not.toBeInTheDocument();
  });
});

describe("DashboardPage: on phones", () => {
  const original = { width: window.innerWidth, matchMedia: window.matchMedia };
  beforeEach(() => {
    Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: 375 });
    window.matchMedia = ((query: string) =>
      ({
        matches: query === "(max-width: 767px)",
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList) as typeof window.matchMedia;
  });
  afterEach(() => {
    Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: original.width });
    window.matchMedia = original.matchMedia;
  });

  it("opens on the period, the hours, Messages to return, then the compact tiles and the chart", async () => {
    withApi();
    withMessages([message()]);
    renderRoutes(routes, { path: "/" });
    const hours = await screen.findByRole("button", { name: /Open/ });
    const period = screen.getByRole("button", { name: /Today/ });
    const messages = await screen.findByRole("region", { name: "Messages to return" });
    const calls = await screen.findByRole("group", { name: "Calls received" });
    const chart = await screen.findByRole("region", { name: "Calls per hour" });
    expect(within(calls).getByText("Calls")).toBeInTheDocument();
    expectInOrder([period, hours, messages, calls, chart]);
    expect(screen.queryByRole("group", { name: "Quick dates" })).not.toBeInTheDocument();
    const tiles = within(screen.getByRole("region", { name: "Headline numbers" })).getAllByRole("group");
    expect(tiles.map((t) => t.getAttribute("aria-label"))).toEqual([
      "Calls received", "Handled by the receptionist", "Average call", "Hung up early", "Minutes on the phone",
    ]);
    expect(within(tiles[2]!).getByText("Avg call")).toBeInTheDocument();
  });

  it("pressing the hours line opens the band beneath it", async () => {
    const user = userEvent.setup();
    withApi();
    renderRoutes(routes, { path: "/" });
    const hours = await screen.findByRole("button", { name: /Open/ });
    expect(hours).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("region", { name: "Today" })).not.toBeInTheDocument();
    await user.click(hours);
    expect(hours).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByRole("region", { name: "Today" })).toBeInTheDocument();
  });

  it("the group lists organisations as rows, with no table, each linking to its dashboard", async () => {
    withApi({ data: makeData([row(), row({ id: 8, name: "Wayne Trading", calls_today: 3 })]) });
    renderRoutes(routes, { path: "/", me: superMe });
    await waitFor(() => expect(screen.queryByRole("table")).not.toBeInTheDocument());
    const list = await screen.findByRole("list", { name: "By organisation" });
    expect(within(list).getByRole("link", { name: /Wayne Trading/ })).toHaveAttribute("href", "/organisations/8");
    expect(screen.queryByRole("region", { name: "Messages to return" })).not.toBeInTheDocument();
  });
});

describe("Hide for now tap target", () => {
  afterEach(resetWidth);

  it.each([
    [375, true],
    [1024, false],
  ])("at %i px, min-h-11 is %s", async (width, expected) => {
    setWidth(width);
    withApi();
    withSetup(setupHalfway);
    renderRoutes(routes, { path: "/", me: makeMe("admin") });
    const button = await screen.findByRole("button", { name: "Hide for now" });
    expect(button.classList.contains("min-h-11")).toBe(expected);
  });
});
