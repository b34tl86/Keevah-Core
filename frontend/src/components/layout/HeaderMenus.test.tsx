import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RequireAuth } from "@/auth/guards";
import { makeMe, renderRoutes } from "@/test/render";
import { UserMenu } from "./HeaderMenus";

const setTheme = vi.hoisted(() => vi.fn());
vi.mock("@/theme/theme", () => ({ useTheme: () => ({ choice: "system", resolved: "light", setTheme }) }));

const setWidth = (w: number) => Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: w });
const original = window.innerWidth;
afterEach(() => {
  setWidth(original);
  setTheme.mockClear();
});

const open = async (width: number) => {
  setWidth(width);
  const { user } = renderRoutes([{ path: "*", element: <UserMenu /> }], { me: makeMe("owner") });
  const trigger = await screen.findByRole("button", { name: /^Account:/ });
  await user.click(trigger);
  return { user, trigger, menu: await screen.findByRole("menu") };
};

describe("UserMenu", () => {
  it("on a phone starts with the clock and offers the three themes", async () => {
    const { user, trigger, menu } = await open(375);
    const first0 = menu.firstElementChild as HTMLElement;
    expect(first0.querySelector("time")).not.toBeNull();
    expect(trigger).toHaveClass("h-11", "min-w-11");
    for (const [name, value] of [["Light", "light"], ["Dark", "dark"], ["System", "system"]] as const) {
      await user.click(within(await screen.findByRole("menu")).getByRole("menuitemradio", { name }));
      expect(setTheme).toHaveBeenLastCalledWith(value);
      await user.click(trigger);
    }
  });

  it("at 1024 px has neither the clock nor the themes", async () => {
    const { menu } = await open(1024);
    expect(menu.querySelector("time")).toBeNull();
    expect(within(menu).queryByRole("menuitemradio")).toBeNull();
  });
});

describe("UserMenu sign-out", () => {
  afterEach(() => localStorage.clear());
  const signOutTo = async (signin: string | null) => {
    if (signin) localStorage.setItem("ng:brand:last", JSON.stringify({ v: 2, tenantId: null, look: null, signin }));
    setWidth(1024);
    const { user, router } = renderRoutes(
      [{ path: "/", element: <RequireAuth><UserMenu /></RequireAuth> }, { path: "/o/:short", element: <p>Branded</p> }, { path: "/login", element: <p>Plain</p> }],
      { me: makeMe("owner") },
    );
    await user.click(await screen.findByRole("button", { name: /^Account:/ }));
    await user.click(await screen.findByRole("menuitem", { name: /sign out/i }));
    return router;
  };
  it("lands on the remembered branded page", async () => {
    const router = await signOutTo("acme");
    await screen.findByText("Branded");
    expect(router.state.location.pathname).toBe("/o/acme");
  });
  it("lands on /login without one", async () => {
    const router = await signOutTo(null);
    await screen.findByText("Plain");
    expect(router.state.location.pathname).toBe("/login");
  });
});
