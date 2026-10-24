import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import type { BoardRow } from "./api";
import { BoardPage } from "./BoardPage";

const row = (overrides: Partial<BoardRow> = {}): BoardRow => ({
  id: 7, name: "Acme Corp", is_active: true, receptionist_name: "Sarah", ai_voice: "Kore", time_zone: "Asia/Dubai",
  open: false, hours_set: true, reopens: "tomorrow at 09:00", hours_today: [], calls_today: 18,
  call_times_today: ["2026-10-24T06:00:00"], last_call_at: "2026-10-24T15:51:00", live_calls: 0,
  ai_problems_24h: 0, failed_emails_24h: 0, ...overrides,
});

function mockBoard(rows: BoardRow[], checks = [{ name: "telephony", label: "Telephony service", status: "ok", detail: "Answering" }]) {
  server.use(
    http.get("/api/board", () => HttpResponse.json({ generated_at: "2026-10-24T18:00:00", organisations: rows })),
    http.get("/api/system/status", () =>
      HttpResponse.json({ version: "0.2.0", environment: "development", live_model: "m", summary_model: "s", checks }),
    ),
  );
}

const routes = [
  { path: "/", element: <BoardPage /> },
  { path: "/organisations/:id", element: <p>Organisation page</p> },
];
const superMe = makeMe("super_admin", { tenant_id: null, tenant_name: null });

describe("BoardPage", () => {
  it("puts every organisation on one board with its identity, status and today's calls", async () => {
    mockBoard([row(), row({ id: 8, name: "Wayne Trading", open: true, hours_today: [["08:00", "20:00"]], reopens: null, calls_today: 3 })]);
    renderRoutes(routes, { path: "/", me: superMe });

    const board = await screen.findByRole("table", { name: "Organisations" });
    const acme = within(board).getByRole("link", { name: "Acme Corp" }).closest("tr")!;
    expect(acme).toHaveTextContent("Sarah · Kore voice · Dubai");
    expect(acme).toHaveTextContent("Closed");
    expect(acme).toHaveTextContent("reopens tomorrow at 09:00");
    expect(acme).toHaveTextContent("18");
    expect(within(acme).getByRole("img", { name: "Closed all day; 1 call today" })).toBeInTheDocument();
    expect(within(board).getByRole("link", { name: "Wayne Trading" }).closest("tr")).toHaveTextContent("Open");
    expect(screen.getByText(/2 organisations · 21 calls today/)).toBeInTheDocument();
  });

  it("opens an organisation from its row", async () => {
    mockBoard([row()]);
    const { user, router } = renderRoutes(routes, { path: "/", me: superMe });
    const board = await screen.findByRole("table", { name: "Organisations" });
    await user.click(within(board).getByRole("link", { name: "Acme Corp" }));
    expect(router.state.location.pathname).toBe("/organisations/7");
  });

  it("lists what needs attention, failures first, each with a way to fix it", async () => {
    mockBoard(
      [row({ ai_problems_24h: 2 }), row({ id: 8, name: "Wayne Trading", failed_emails_24h: 4 })],
      [{ name: "telephony", label: "Telephony service", status: "error", detail: "Not reachable on 127.0.0.1:4573" }],
    );
    renderRoutes(routes, { path: "/", me: superMe });
    const attention = await screen.findByRole("region", { name: "Needs attention" });
    const items = await within(attention).findAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual([
      expect.stringContaining("Telephony service"),
      expect.stringContaining("4 call summaries couldn't be emailed"),
      expect.stringContaining("2 calls couldn't reach the AI"),
    ]);
    expect(within(items[1]!).getByRole("link", { name: "Check email notifications" })).toHaveAttribute(
      "href",
      "/settings/reception?tenant_id=8#notifications",
    );
  });

  it("says plainly when nothing needs attention", async () => {
    mockBoard([row()]);
    renderRoutes(routes, { path: "/", me: superMe });
    expect(await screen.findByText("Nothing right now. Every organisation is running normally.")).toBeInTheDocument();
  });

  it("points to adding the first organisation when there are none", async () => {
    mockBoard([]);
    renderRoutes(routes, { path: "/", me: superMe });
    expect(await screen.findByText("No organisations yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add an organisation" })).toHaveAttribute("href", "/settings/organisations");
  });
});
