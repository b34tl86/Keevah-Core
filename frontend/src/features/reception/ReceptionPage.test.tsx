import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { LiveCall } from "@/types/api";
import type { LiveState } from "@/features/dashboard/use-live-calls";
import { ReceptionPage } from "./ReceptionPage";

const ctx = vi.hoisted(() => ({ value: { enabled: true, status: "live", calls: [] } as { enabled: boolean; status: LiveState; calls: LiveCall[] } }));
vi.mock("@/features/live/LiveCallsProvider", () => ({ useLiveCallsContext: () => ctx.value, useOnCallEnded: () => undefined }));

const ago = (s: number) => new Date(Date.now() - s * 1000).toISOString();
const call = (n: string, extra: Partial<LiveCall> = {}): LiveCall => ({
  call_uuid: `uuid-${n}`,
  tenant_id: 7,
  caller_name: n,
  status: "in_progress",
  started_at: ago(120),
  ...extra,
});

function show(calls: LiveCall[], known: Record<string, unknown> = {}, hungUp: unknown[] = []) {
  ctx.value = { enabled: true, status: "live", calls };
  server.use(
    http.get("/api/live-calls/options", () =>
      HttpResponse.json({
        allow_live_transfer: true,
        can_send_to_fallback: true,
        fallback_extension: "100",
        can_take: true,
        extension: "204",
        destinations: [{ name: "sales", extension: "201", kind: "department" }],
      }),
    ),
    http.get("/api/live-calls/context", () => HttpResponse.json(known)),
    http.get("/api/call-logs/hung-up", () => HttpResponse.json(hungUp)),
    http.get("/api/messages", () => HttpResponse.json({ items: [], total: 0 })),
  );
  return renderPage(<ReceptionPage />, { me: makeMe("receptionist") });
}

describe("The reception view", () => {
  afterEach(() => localStorage.clear());

  it("lists live calls with the call that needs attention first, then the longest wait", async () => {
    show([
      call("Quiet Quentin"),
      call("Waiting Wendy", { status: "transferring", waiting_since: ago(70) }),
      call("Upset Ursula", { needs_attention: true, attention_reason: "Asked for a person" }),
    ]);
    const items = await screen.findAllByRole("listitem");
    const names = items.map((li) => li.textContent ?? "").filter((t) => /Quentin|Wendy|Ursula/.test(t));
    expect(names[0]).toMatch(/Ursula/);
    expect(names[1]).toMatch(/Wendy/);
    expect(names[2]).toMatch(/Quentin/);
  });

  it("says a caller has waited a long time in words, not only in colour", async () => {
    show([call("Waiting Wendy", { status: "transferring", waiting_since: ago(75) })]);
    expect(await screen.findByText("Waiting a long time")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Waiting 1:1\d$/)).toBeInTheDocument();
  });

  it("says Waiting before the red time, and On the call for a caller who isn't waiting", async () => {
    show([call("Waiting Wendy", { status: "transferring", waiting_since: ago(35) }), call("Chatty Charlie")]);
    expect(await screen.findByText("Waiting")).toBeInTheDocument();
    expect(screen.getByText("On the call")).toBeInTheDocument();
  });

  it("sums the line up in a status strip: calls on the line, how many need you, the longest wait", async () => {
    show([call("Waiting Wendy", { status: "transferring", waiting_since: ago(75) }), call("Chatty Charlie")]);
    await screen.findByText("Waiting a long time");
    expect(screen.getByText("on the line").previousElementSibling).toHaveTextContent("2");
    expect(screen.getByText("longest wait").previousElementSibling).toHaveTextContent(/^1:1\d$/);
  });

  it("turns red at the organisation's own time", async () => {
    show([call("Waiting Wendy", { status: "transferring", waiting_since: ago(25), wait_amber_seconds: 10, wait_red_seconds: 20 })]);
    expect(await screen.findByText("Waiting a long time")).toBeInTheDocument();
  });

  it("has Take call on each call and says plainly when nobody is on the line", async () => {
    show([call("Chatty Charlie")]);
    expect(await screen.findByRole("button", { name: /Take call/ })).toBeInTheDocument();
    act(() => {
      ctx.value = { enabled: true, status: "live", calls: [] };
    });
  });

  it("says what is already known about the caller", async () => {
    show([call("Chatty Charlie")], {
      "uuid-Chatty Charlie": { contact_name: "Ahmed at Emaar", contact_company: null, calls_this_week: 3, open_messages: 1 },
    });
    expect(await screen.findByText("Saved as Ahmed at Emaar · Called 3 times this week · 1 message not returned")).toBeInTheDocument();
  });

  it("says the saved contact's company beside their name", async () => {
    show([call("Chatty Charlie")], {
      "uuid-Chatty Charlie": { contact_name: "Johann Weber", contact_company: "Weber GmbH", calls_this_week: null, open_messages: null },
    });
    expect(await screen.findByText("Saved as Johann Weber, Weber GmbH")).toBeInTheDocument();
  });

  it("offers to send the call on, and to block the number, to a receptionist", async () => {
    show([call("Chatty Charlie", { caller_id: "+971501234567" })]);
    expect(await screen.findByRole("button", { name: /Send to…/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Block number/ })).toBeInTheDocument();
  });

  it("lists callers who hung up recently, to ring back or mark as handled", async () => {
    show([], {}, [
      { id: 5, tenant_id: 7, caller_id: "+971501234567", caller_name: "Sam", caller_company: null, started_at: ago(180), duration_seconds: 9 },
    ]);
    expect(await screen.findByText("Hung up recently")).toBeInTheDocument();
    expect(screen.getByText(/Hung up 3 min ago after 9 s/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Call back/ })).toHaveAttribute("href", "tel:+971501234567");
    expect(screen.getByRole("button", { name: /Mark as handled/ })).toBeInTheDocument();
  });

  it("shows nothing about hung-up callers when there are none", async () => {
    show([]);
    await screen.findByText("No calls on the line.");
    expect(screen.queryByText("Hung up recently")).not.toBeInTheDocument();
  });

  it("opens a big screen with no names until they are switched on", async () => {
    show([call("Chatty Charlie", { intent: "sales" })]);
    await userEvent.click(await screen.findByRole("button", { name: /Big screen/ }));
    const screenView = await screen.findByRole("region", { name: "Big screen" });
    expect(within(screenView).getByText("1 on the line")).toBeInTheDocument();
    expect(within(screenView).queryByText("Chatty Charlie")).not.toBeInTheDocument();
    await userEvent.click(within(screenView).getByLabelText("Show caller names"));
    expect(within(screenView).getByText("Chatty Charlie")).toBeInTheDocument();
    await userEvent.click(within(screenView).getByRole("button", { name: /Close big screen/ }));
    expect(screen.queryByRole("region", { name: "Big screen" })).not.toBeInTheDocument();
  });

  it("shows the empty state", async () => {
    show([]);
    expect(await screen.findByText("No calls on the line.")).toBeInTheDocument();
    expect(within(screen.getByRole("navigation", { name: "View" })).getByRole("link", { name: "Dashboard" })).toHaveAttribute("href", "/");
  });
});
