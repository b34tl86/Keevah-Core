import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeMe, renderRoutes } from "@/test/render";
import { PhoneTabBar } from "./PhoneTabBar";

const total = vi.hoisted(() => ({ value: 0 as number | null }));
vi.mock("@/features/messages/use-messages-total", async (orig) => ({
  ...(await orig<typeof import("@/features/messages/use-messages-total")>()),
  useMessagesTotal: () => total.value,
}));

const setWidth = (w: number) => Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: w });
const original = window.innerWidth;
afterEach(() => {
  setWidth(original);
  total.value = 0;
});

const routes = [{ path: "*", element: (<><PhoneTabBar /><p>page</p></>) }];

describe("PhoneTabBar", () => {
  it("marks the current tab at 375 px", async () => {
    setWidth(375);
    renderRoutes(routes, { me: makeMe("owner"), path: "/call-logs" });
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Calls" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Dashboard" })).not.toHaveAttribute("aria-current");
  });

  it("caps the Messages badge at 99+", async () => {
    setWidth(375);
    total.value = 120;
    renderRoutes(routes, { me: makeMe("owner") });
    expect(await screen.findByText("99+")).toBeInTheDocument();
  });

  it("is not rendered at 1024 px", async () => {
    setWidth(1024);
    renderRoutes(routes, { me: makeMe("owner") });
    await screen.findByText("page");
    expect(screen.queryByRole("navigation", { name: "Main" })).not.toBeInTheDocument();
  });
});
