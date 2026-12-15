import { act, renderHook, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { LiveCall, LiveCallOptions } from "@/types/api";
import type { LiveState } from "@/features/dashboard/use-live-calls";
import { LiveStrip, useAnnounce } from "./LiveStrip";

const ctx = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  type Ctx = { enabled: boolean; status: LiveState; calls: LiveCall[] };
  const store = {
    value: { enabled: true, status: "live", calls: [] } as Ctx,
    subscribe: (fn: () => void) => (listeners.add(fn), () => void listeners.delete(fn)),
    set(value: Ctx) {
      store.value = value;
      listeners.forEach((fn) => fn());
    },
  };
  return store;
});
vi.mock("./LiveCallsProvider", async () => {
  const { useSyncExternalStore } = await import("react");
  return { useLiveCallsContext: () => useSyncExternalStore(ctx.subscribe, () => ctx.value) };
});

const OPTIONS: LiveCallOptions = {
  allow_live_transfer: true,
  can_send_to_fallback: true,
  fallback_extension: "100",
  can_take: true,
  extension: "204",
  destinations: [],
};
const call = (n: number, tenant = 7, extra: Partial<LiveCall> = {}): LiveCall => ({
  call_uuid: `uuid-${n}`,
  tenant_id: tenant,
  caller_name: `Caller ${n}`,
  status: "in_progress",
  started_at: `2026-12-05T10:0${n}:00`,
  ...extra,
});

function mockContext(calls: LiveCall[], status: LiveState = "live") {
  act(() => ctx.set({ enabled: true, status, calls }));
}

describe("LiveStrip", () => {
  afterEach(() => vi.useRealTimers());

  it("shows the count and opens the sheet", async () => {
    server.use(http.get("/api/live-calls/options", () => HttpResponse.json(OPTIONS)));
    mockContext([call(1), call(2)]);
    const { user } = renderPage(<LiveStrip />, { me: makeMe("receptionist") });
    await user.click(screen.getByRole("button", { name: "2 on the line now. Open live calls" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getAllByRole("listitem")).toHaveLength(2);
    expect(await within(dialog).findAllByRole("button", { name: /Send to fallback/ })).toHaveLength(2);
    expect(within(dialog).getByRole("button", { name: "Close live calls" })).toBeInTheDocument();
  });

  it("hides at zero and the sheet closes", async () => {
    server.use(http.get("/api/live-calls/options", () => HttpResponse.json(OPTIONS)));
    mockContext([call(1)]);
    const { user } = renderPage(<LiveStrip />, { me: makeMe("receptionist") });
    await user.click(screen.getByRole("button", { name: "1 on the line now. Open live calls" }));
    await screen.findByRole("dialog");
    mockContext([]);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(screen.queryByRole("button", { name: /on the line now/, hidden: true })).not.toBeInTheDocument());
  });

  it("doesn't reopen the sheet by itself when a new call arrives after the line went quiet", async () => {
    server.use(http.get("/api/live-calls/options", () => HttpResponse.json(OPTIONS)));
    mockContext([call(1)]);
    const { user } = renderPage(<LiveStrip />, { me: makeMe("receptionist") });
    await user.click(screen.getByRole("button", { name: "1 on the line now. Open live calls" }));
    await screen.findByRole("dialog");
    mockContext([]);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    const focused = document.activeElement;
    mockContext([call(3)]);
    expect(await screen.findByRole("button", { name: "1 on the line now. Open live calls" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.activeElement).toBe(focused);
    // A tap still opens it.
    await user.click(screen.getByRole("button", { name: "1 on the line now. Open live calls" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("slides out before it unmounts, and is out of the accessibility tree while leaving", () => {
    vi.useFakeTimers();
    mockContext([call(1)]);
    renderPage(<LiveStrip />, { me: makeMe("receptionist") });
    const button = screen.getByRole("button", { name: "1 on the line now. Open live calls" });
    const strip = button.parentElement!;
    mockContext([]);
    expect(strip).toBeInTheDocument();
    expect(strip).toHaveAttribute("aria-hidden", "true");
    expect(strip.className).toContain("slide-out-to-bottom-full");
    expect(screen.queryByRole("button", { name: /on the line now/ })).not.toBeInTheDocument();
    act(() => void vi.advanceTimersByTime(150));
    expect(strip).not.toBeInTheDocument();
  });

  it("never says nobody is on the line when calls arrive after a quiet start", () => {
    vi.useFakeTimers();
    mockContext([], "connecting");
    renderPage(<LiveStrip />, { me: makeMe("receptionist") });
    const region = () => screen.getByRole("status", { name: "" });
    expect(region()).toHaveTextContent("");
    mockContext([call(1), call(2)], "live");
    expect(region()).not.toHaveTextContent("Nobody on the line");
    act(() => void vi.advanceTimersByTime(0));
    expect(region()).toHaveTextContent("2 on the line now");
    mockContext([]);
    act(() => void vi.advanceTimersByTime(10_000));
    expect(region()).toHaveTextContent("Nobody on the line");
  });

  it("tells the person when taking a call from the strip fails, and the button stays usable", async () => {
    server.use(
      http.get("/api/live-calls/options", () => HttpResponse.json(OPTIONS)),
      http.post("/api/live-calls/:uuid/take", () => HttpResponse.json({ detail: "Already taken by Alex Kim." }, { status: 409 })),
    );
    mockContext([call(1)]);
    const { user } = renderPage(<LiveStrip />, { me: makeMe("receptionist") });
    const take = await screen.findByRole("button", { name: "Take" });
    await user.click(take);
    expect(await screen.findByText("Already taken by Alex Kim.")).toBeInTheDocument();
    expect(take).toBeEnabled();
  });

  it("keeps the calls while reconnecting", () => {
    mockContext([call(1)], "reconnecting");
    renderPage(<LiveStrip />, { me: makeMe("receptionist") });
    expect(screen.getByRole("button", { name: "1 on the line now. Open live calls" })).toBeInTheDocument();
  });

  it("renders nothing when the stream is off", () => {
    act(() => ctx.set({ enabled: false, status: "connecting", calls: [] }));
    const { container } = renderPage(<LiveStrip />, { me: makeMe("receptionist") });
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(container.querySelector("[aria-live]:not([data-react-aria-top-layer])")).toBeNull();
  });

  it("uses each call's own organisation", async () => {
    const tenants: (string | null)[] = [];
    server.use(
      http.get("/api/live-calls/options", ({ request }) => {
        tenants.push(new URL(request.url).searchParams.get("tenant_id"));
        return HttpResponse.json(OPTIONS);
      }),
    );
    mockContext([call(1, 9)]);
    renderPage(<LiveStrip />, { me: makeMe("super_admin") });
    expect(await screen.findByRole("button", { name: "Take" })).toBeInTheDocument();
    expect(tenants).toContain("9");
    expect(tenants.every((t) => t === "9")).toBe(true);
  });
});

describe("the sheet's call cards", () => {
  const open = async (calls: LiveCall[], me = makeMe("receptionist")) => {
    server.use(http.get("/api/live-calls/options", () => HttpResponse.json(OPTIONS)));
    mockContext(calls);
    const { user } = renderPage(<LiveStrip />, { me });
    await user.click(screen.getByRole("button", { name: /on the line now. Open live calls/ }));
    return within(await screen.findByRole("dialog"));
  };

  it("shows the department, and who is putting the call through", async () => {
    const dialog = await open([call(1, 7, { department: "billing_team", taken_by: "Alex Kim" })]);
    expect(dialog.getByText("Billing team")).toBeInTheDocument();
    expect(dialog.getByText("Being put through by Alex Kim")).toBeInTheDocument();
  });

  it("names each call's organisation for an operator with none active", async () => {
    server.use(
      http.get("/api/tenants", () =>
        HttpResponse.json([
          { id: 7, name: "Acme Corp" },
          { id: 9, name: "Birch Dental" },
        ]),
      ),
    );
    const dialog = await open([call(1, 7), call(2, 9)], makeMe("super_admin"));
    expect(await dialog.findByText("Acme Corp")).toBeInTheDocument();
    expect(dialog.getByText("Birch Dental")).toBeInTheDocument();
  });

  it("leaves the organisation out for a member, whose calls are all one organisation's", async () => {
    const dialog = await open([call(1, 7)]);
    expect(dialog.queryByText("Acme Corp")).not.toBeInTheDocument();
  });
});

describe("useAnnounce", () => {
  afterEach(() => vi.useRealTimers());

  it("announces once, then the latest count after 10 s", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ n }) => useAnnounce(n), { initialProps: { n: 1 } });
    expect(result.current).toBe("1 on the line now");
    rerender({ n: 2 });
    rerender({ n: 3 });
    act(() => void vi.advanceTimersByTime(9_000));
    expect(result.current).toBe("1 on the line now");
    act(() => void vi.advanceTimersByTime(1_000));
    expect(result.current).toBe("3 on the line now");
  });

  it("says nobody is on the line at zero", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ n }) => useAnnounce(n), { initialProps: { n: 1 } });
    rerender({ n: 0 });
    act(() => void vi.advanceTimersByTime(10_000));
    expect(result.current).toBe("Nobody on the line");
  });
});
