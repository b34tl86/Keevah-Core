import { act, renderHook } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { setActiveOrgId } from "@/auth/active-org";
import { onScopeChanged, sessionFlag } from "@/lib/session";
import { liveCallsReducer, RETRY_MIN_MS, useLiveCalls } from "./use-live-calls";

// A controllable stand-in for the browser's EventSource.
class FakeEventSource {
  static instances: FakeEventSource[] = [];
  listeners = new Map<string, Array<(e: MessageEvent) => void>>();
  closed = false;
  url: string;
  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }
  addEventListener(type: string, fn: (e: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), fn]);
  }
  emit(type: string, data?: unknown) {
    const event = new MessageEvent(type, { data: data === undefined ? undefined : JSON.stringify(data) });
    for (const fn of this.listeners.get(type) ?? []) fn(event);
  }
  close() {
    this.closed = true;
  }
}

beforeEach(() => {
  FakeEventSource.instances = [];
  vi.stubGlobal("EventSource", FakeEventSource);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const call = (uuid: string, extra: object = {}) => ({ call_uuid: uuid, tenant_id: 7, ...extra });

describe("liveCallsReducer", () => {
  it("replaces on snapshot, merges updates, removes ended calls", () => {
    let state = liveCallsReducer({ status: "connecting", calls: new Map() }, { type: "snapshot", calls: [call("a")] });
    expect(state.status).toBe("live");
    state = liveCallsReducer(state, { type: "update", call: call("a", { status: "transferring" }) });
    state = liveCallsReducer(state, { type: "update", call: call("a", { caller_name: "Alice" }) });
    expect(state.calls.get("a")).toMatchObject({ status: "transferring", caller_name: "Alice" });
    state = liveCallsReducer(state, { type: "ended", uuid: "a" });
    expect(state.calls.size).toBe(0);
  });
});

describe("useLiveCalls", () => {
  it("tracks snapshot, updates and endings, and reports endings", () => {
    const onCallEnded = vi.fn();
    const { result } = renderHook(() => useLiveCalls({ onCallEnded }));
    const es = FakeEventSource.instances[0]!;
    expect(es.url).toBe("/api/events/calls");
    expect(result.current.status).toBe("connecting");

    act(() => es.emit("snapshot", { calls: [call("b", { started_at: "2026-10-23 10:05:00" }), call("a", { started_at: "2026-10-23 10:00:00" })] }));
    expect(result.current.status).toBe("live");
    expect(result.current.calls.map((c) => c.call_uuid)).toEqual(["a", "b"]); // oldest first

    act(() => es.emit("call_update", { call: call("c") }));
    expect(result.current.calls).toHaveLength(3);

    act(() => es.emit("call_ended", { call_uuid: "a" }));
    expect(result.current.calls.map((c) => c.call_uuid)).toEqual(["b", "c"]);
    expect(onCallEnded).toHaveBeenCalledWith("a");
  });

  it("ignores malformed events instead of crashing", () => {
    const { result } = renderHook(() => useLiveCalls());
    const es = FakeEventSource.instances[0]!;
    act(() => {
      for (const fn of es.listeners.get("call_update") ?? []) fn(new MessageEvent("call_update", { data: "{not json" }));
    });
    expect(result.current.calls).toEqual([]);
  });

  it("on error: closes, refreshes the session, then reconnects with backoff", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    sessionFlag.set(true);
    let refreshes = 0;
    server.use(
      http.post("/auth/refresh", () => {
        refreshes += 1;
        return HttpResponse.json({});
      }),
    );
    const { result, unmount } = renderHook(() => useLiveCalls());
    const first = FakeEventSource.instances[0]!;
    act(() => first.emit("error"));
    expect(first.closed).toBe(true);
    expect(result.current.status).toBe("reconnecting");

    await vi.waitFor(() => expect(refreshes).toBe(1));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(RETRY_MIN_MS);
    });
    expect(FakeEventSource.instances).toHaveLength(2);

    unmount();
    expect(FakeEventSource.instances[1]!.closed).toBe(true);
  });
});

describe("useLiveCalls and the organisation", () => {
  it("opens the stream for the active organisation and reconnects when it changes", () => {
    setActiveOrgId(7);
    const { rerender } = renderHook(({ organisation }) => useLiveCalls({ organisation }), {
      initialProps: { organisation: 7 as number | null },
    });
    setActiveOrgId(9);
    rerender({ organisation: 9 });
    expect(FakeEventSource.instances.map((e) => e.url)).toEqual([
      "/api/events/calls?tenant_id=7",
      "/api/events/calls?tenant_id=9",
    ]);
    expect(FakeEventSource.instances[0]!.closed).toBe(true);
  });

  it("asks me again when the stream drops", () => {
    setActiveOrgId(7);
    let signals = 0;
    const stop = onScopeChanged(() => (signals += 1));
    renderHook(() => useLiveCalls({ organisation: 7 }));
    act(() => FakeEventSource.instances[0]!.emit("error"));
    stop();
    expect(signals).toBe(1);
  });
});
