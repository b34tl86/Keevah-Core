import { act, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import type { BoardRow } from "@/features/board/api";
import { makeCallLog, makeMe, makeTenant, renderRoutes } from "@/test/render";
import { DashboardPage } from "./DashboardPage";

// Connects and immediately reports "no calls in progress".
class EmptyEventSource {
  addEventListener(type: string, fn: (e: MessageEvent) => void) {
    if (type === "snapshot") setTimeout(() => fn(new MessageEvent("snapshot", { data: '{"calls":[]}' })), 0);
  }
  close() {}
}

beforeEach(() => vi.stubGlobal("EventSource", EmptyEventSource));
afterEach(() => vi.unstubAllGlobals());

const metrics = { calls_today: 42, active_calls: 3, avg_duration_seconds: 130, transfer_rate: 0.183 };
const row: BoardRow = {
  id: 7, name: "Acme Corp", is_active: true, receptionist_name: "Sarah", ai_voice: "Kore", time_zone: "Asia/Dubai",
  open: true, hours_set: true, reopens: null, hours_today: [["09:00", "18:00"]], calls_today: 42,
  call_times_today: ["2026-10-24T06:00:00"], last_call_at: "2026-10-24T06:00:00", live_calls: 0,
  ai_problems_24h: 0, failed_emails_24h: 0,
};

function withApi(items = [makeCallLog()]) {
  server.use(
    http.get("/api/metrics", () => HttpResponse.json(metrics)),
    http.get("/api/board", () => HttpResponse.json({ generated_at: "2026-10-24T06:00:00", organisations: [row] })),
    http.get("/api/call-logs", ({ request }) => {
      const url = new URL(request.url);
      return HttpResponse.json({ items, total: items.length, page: 1, page_size: Number(url.searchParams.get("page_size")) });
    }),
    http.get("/api/tenants", () => HttpResponse.json([makeTenant()])),
  );
}

const routes = [
  { path: "/", element: <DashboardPage /> },
  { path: "/call-logs/:id", element: <p>Call detail</p> },
  { path: "/call-logs", element: <p>All logs</p> },
];

describe("DashboardPage", () => {
  it("leads with the organisation's own row: who answers, open or closed, today's figures in a sentence", async () => {
    withApi();
    renderRoutes(routes, { path: "/" });
    const today = await screen.findByRole("region", { name: "Today" });
    expect(within(today).getByText("Sarah answers · Kore voice · Dubai")).toBeInTheDocument();
    expect(within(today).getByText("Open")).toBeInTheDocument();
    expect(today).toHaveTextContent("42 calls today");
    expect(today).toHaveTextContent("2m 10s average call");
    expect(today).toHaveTextContent("18% put through to staff");
    expect(within(today).getByRole("img", { name: "Open 09:00 to 18:00; 1 call today" })).toBeInTheDocument();
    expect(document.title).toMatch(/^Acme Corp/);
  });

  it("lists recent calls, each linking to its detail", async () => {
    withApi([makeCallLog({ id: 9, caller_name: "Alice Wong", disposition: "voicemail" })]);
    const { user, router } = renderRoutes(routes, { path: "/" });
    const link = await screen.findByRole("link", { name: "Alice Wong" });
    expect(screen.getByText("Message taken")).toBeInTheDocument();
    await user.click(link);
    expect(router.state.location.pathname).toBe("/call-logs/9");
  });

  it("renders caller-supplied text as text", async () => {
    withApi([makeCallLog({ caller_name: "<script>alert(1)</script>" })]);
    renderRoutes(routes, { path: "/" });
    expect(await screen.findByText("<script>alert(1)</script>")).toBeInTheDocument();
    expect(document.querySelector("script")).toBeNull();
  });

  it("adds an organisation column for super admins", async () => {
    withApi();
    renderRoutes(routes, { path: "/", me: makeMe("super_admin") });
    const table = await screen.findByRole("table");
    expect(within(table).getByRole("columnheader", { name: "Organisation" })).toBeInTheDocument();
    expect(await within(table).findByText("Acme Corp")).toBeInTheDocument();
  });

  it("shows an empty state, pointing admins at the PBX settings", async () => {
    withApi([]);
    renderRoutes(routes, { path: "/", me: makeMe("admin") });
    expect(await screen.findByText("No calls yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Check the PBX connection" })).toHaveAttribute("href", "/settings/reception");
    expect(screen.getByText("No calls in progress.")).toBeInTheDocument();
  });

  it("gracefully transitions ending calls to a summarizing state", async () => {
    let callEndedListener: ((e: MessageEvent) => void) | undefined;
    class ControllableEventSource {
      addEventListener(type: string, fn: (e: MessageEvent) => void) {
        if (type === "snapshot") {
          setTimeout(() => {
            fn(
              new MessageEvent("snapshot", {
                data: JSON.stringify({
                  calls: [{ call_uuid: "uuid-1", caller_name: "Bob Builder", caller_id: "+15550100", status: "in_progress" }],
                }),
              }),
            );
          }, 0);
        }
        if (type === "call_ended") {
          callEndedListener = fn;
        }
      }
      close() {}
    }
    vi.stubGlobal("EventSource", ControllableEventSource);
    withApi([]);

    const { user } = renderRoutes(routes, { path: "/" });
    expect(await screen.findByText("Bob Builder")).toBeInTheDocument();

    await user.click(screen.getByText("Bob Builder"));
    expect(screen.getByText("Call in progress. Details fill in as the receptionist learns them.")).toBeInTheDocument();

    // Trigger call ending while dialog is open
    act(() => {
      callEndedListener?.(
        new MessageEvent("call_ended", {
          data: JSON.stringify({ call_uuid: "uuid-1" }),
        }),
      );
    });

    // The dialog should NOT close; it should transition to the summarizing state
    expect(screen.getByText("Call ended. Details gathered by the receptionist are preserved below.")).toBeInTheDocument();
    expect(screen.getByText("Call ended")).toBeInTheDocument();
    expect(screen.getByText(/The AI receptionist is generating the call transcript/)).toBeInTheDocument();
  });
});
