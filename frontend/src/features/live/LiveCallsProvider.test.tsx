import { act, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider, ME_KEY } from "@/auth/auth";
import { makeMe } from "@/test/render";
import type { Me } from "@/types/api";
import {
  LiveCallsProvider,
  useLiveCallsContext,
  useOnCallEnded,
} from "./LiveCallsProvider";

const call = (uuid: string, tenant: number) => ({
  call_uuid: uuid,
  tenant_id: tenant,
  started_at: "2026-10-23T10:00:00",
});

let sources: { fire: (type: string, data: unknown) => void }[] = [];
const Source = vi.fn(function (this: unknown) {
  const handlers: Record<string, (e: MessageEvent) => void> = {};
  Object.assign(this as object, {
    addEventListener: (type: string, fn: (e: MessageEvent) => void) =>
      (handlers[type] = fn),
    close() {},
  });
  sources.push({
    fire: (type, data) =>
      handlers[type]?.(new MessageEvent(type, { data: JSON.stringify(data) })),
  });
});

function setup(me: Me, ui: React.ReactNode) {
  vi.stubGlobal("EventSource", Source);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  client.setQueryData(ME_KEY, me);
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <LiveCallsProvider>{ui}</LiveCallsProvider>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

function Reader({ name = "r" }: { name?: string }) {
  const { enabled, calls } = useLiveCallsContext();
  return (
    <p data-testid={name}>
      {String(enabled)}:{calls.map((c) => c.tenant_id).join(",")}
    </p>
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  Source.mockClear();
  sources = [];
});

describe("LiveCallsProvider", () => {
  it("opens no stream without dashboard.view", () => {
    const me = makeMe("admin");
    me.active!.capabilities = me.active!.capabilities.filter(
      (c) => c !== "dashboard.view",
    );
    setup(me, <Reader />);
    expect(Source).not.toHaveBeenCalled();
    expect(screen.getByTestId("r")).toHaveTextContent("false:");
  });

  it("shares one stream between two readers", () => {
    setup(
      makeMe("admin"),
      <>
        <Reader name="a" />
        <Reader name="b" />
      </>,
    );
    expect(Source).toHaveBeenCalledTimes(1);
  });

  it("filters an operator's calls to the active organisation", () => {
    const me = makeMe("super_admin", {
      active: { ...makeMe("admin").active!, tenant_id: 7 },
    });
    setup(me, <Reader />);
    act(() =>
      sources[0]!.fire("snapshot", { calls: [call("a", 7), call("b", 9)] }),
    );
    expect(screen.getByTestId("r")).toHaveTextContent("true:7");
  });

  it("calls every ended listener", () => {
    const one = vi.fn();
    const two = vi.fn();
    function Listeners() {
      useOnCallEnded(one);
      useOnCallEnded(two);
      return null;
    }
    setup(makeMe("admin"), <Listeners />);
    act(() => sources[0]!.fire("call_ended", { call_uuid: "abc" }));
    expect(one).toHaveBeenCalledWith("abc");
    expect(two).toHaveBeenCalledWith("abc");
  });
});
