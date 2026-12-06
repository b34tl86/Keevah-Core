import { screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeMe, renderRoutes } from "@/test/render";
import { AppShell } from "./AppShell";

const live = vi.hoisted(() => ({ calls: [] as unknown[] }));
vi.mock("@/features/live/LiveCallsProvider", () => ({
  LiveCallsProvider: ({ children }: { children: ReactNode }) => children,
  useLiveCallsContext: () => ({ enabled: true, status: "live", calls: live.calls }),
}));
vi.mock("@/features/live/LiveStrip", () => ({ LiveStrip: () => <div data-testid="strip" /> }));
vi.mock("@/features/messages/use-messages-total", async (orig) => ({
  ...(await orig<typeof import("@/features/messages/use-messages-total")>()),
  useMessagesTotal: () => 0,
}));

const setWidth = (w: number) => Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: w });
const original = window.innerWidth;
afterEach(() => {
  setWidth(original);
  live.calls = [];
});

const show = async (width: number) => {
  setWidth(width);
  renderRoutes([{ element: <AppShell />, children: [{ path: "*", element: <p>page</p> }] }], { me: makeMe("owner") });
  await screen.findByText("page");
  return screen.getByRole("main");
};

describe("AppShell", () => {
  it("on a phone drops the trigger, clock and theme menu, and pads main for the tab bar", async () => {
    const main = await show(375);
    expect(screen.queryByRole("button", { name: "Toggle navigation" })).toBeNull();
    expect(document.querySelector("header time")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Theme:/ })).toBeNull();
    expect(await screen.findByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(main.style.paddingBottom).toContain("64px");
    expect(main.style.paddingBottom).toContain("env(safe-area-inset-bottom)");
    expect(main.style.paddingBottom).not.toContain("60px");
  });

  it("on a phone adds the strip's 60 px while a call is live", async () => {
    live.calls = [{ call_uuid: "a" }];
    const main = await show(375);
    expect(await screen.findByTestId("strip")).toBeInTheDocument();
    expect(main.style.paddingBottom).toContain("60px");
  });

  it("sets --phone-bottom to the tab bar's height without the strip", async () => {
    await show(375);
    const shell = document.querySelector<HTMLElement>('[data-slot="sidebar-inset"]')!;
    expect(shell.style.getPropertyValue("--phone-bottom")).toBe("calc(64px + env(safe-area-inset-bottom))");
  });

  it("adds the strip's 60 px to --phone-bottom while a call is live", async () => {
    live.calls = [{ call_uuid: "a" }];
    await show(375);
    const shell = document.querySelector<HTMLElement>('[data-slot="sidebar-inset"]')!;
    expect(shell.style.getPropertyValue("--phone-bottom")).toBe("calc(64px + env(safe-area-inset-bottom) + 60px)");
  });

  it("at 1024 px keeps the trigger, clock and theme menu, with no tab bar or strip", async () => {
    const main = await show(1024);
    expect(screen.getByRole("button", { name: "Toggle navigation" })).toBeInTheDocument();
    expect(document.querySelector("header time")).not.toBeNull();
    expect(screen.getByRole("button", { name: /^Theme:/ })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Main" })).toBeNull();
    expect(screen.queryByTestId("strip")).toBeNull();
    expect(main.style.paddingBottom).toBe("");
    const shell = document.querySelector<HTMLElement>('[data-slot="sidebar-inset"]')!;
    expect(shell.style.getPropertyValue("--phone-bottom")).toBe("0px");
  });
});
