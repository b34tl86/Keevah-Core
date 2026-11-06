import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { AppShell } from "@/components/layout/AppShell";
import { SettingsLayout } from "@/features/settings/SettingsLayout";
import { formPageRoutes } from "@/features/settings/page-routes";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";

const tenant = makeTenant();

function mockApi() {
  server.use(
    http.get("/api/tenants", () => HttpResponse.json([tenant])),
    http.get("/api/tenants/:id", () => HttpResponse.json(tenant)),
    http.get("/api/tenants/:id/ai-notice", () =>
      HttpResponse.json({ enabled: true, text: "Hello.", is_default: true, audio_ready: true, problem: null }),
    ),
    http.get("/api/voices", () => HttpResponse.json([])),
    http.get("/api/board", () => HttpResponse.json({ generated_at: "2026-10-26T10:00:00", organisations: [] })),
  );
}

// As in the app: every page sits in the shell, and settings pages in the Settings layout.
const routes: RouteObject[] = [
  {
    element: <AppShell />,
    children: [
      { index: true, element: <button type="button">Overview action</button> },
      { path: "account", element: <p>My account page</p> },
      {
        path: "settings",
        element: <SettingsLayout />,
        children: formPageRoutes(),
      },
    ],
  },
];

const renderApp = (path: string, me: Me = makeMe("admin")) => {
  mockApi();
  return renderRoutes(routes, { path, me });
};

const searchBox = () => screen.findByRole("combobox", { name: "Search settings" });

describe("the Settings menu's search box", () => {
  it("opens the setting picked on the page it is on, with its field focused", async () => {
    const { user, router } = renderApp("/settings/receptionist");
    await screen.findByRole("heading", { level: 1, name: "Voice and greeting" });
    await user.click(screen.getByRole("button", { name: "Search settings" }));
    await user.type(await searchBox(), "ring");
    await user.click(screen.getByRole("option", { name: /Ring a person for/ }));

    expect(router.state.location.pathname).toBe("/settings/call-timing");
    expect(router.state.location.hash).toBe("#call-ring_seconds");
    await screen.findByRole("heading", { level: 1, name: "Call timing" });
    await waitFor(() => expect(screen.getByLabelText("Ring a person for")).toHaveFocus());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("starts the search with a key typed on it", async () => {
    const { user } = renderApp("/settings/receptionist");
    const box = await screen.findByRole("button", { name: "Search settings" });
    expect(box).toHaveAttribute("aria-keyshortcuts", "Control+K Meta+K");
    box.focus();
    await user.keyboard("v");
    expect(await searchBox()).toHaveValue("v");
  });
});

describe("Ctrl+K", () => {
  it("opens the search on the dashboard", async () => {
    const { user } = renderApp("/");
    await screen.findByRole("button", { name: "Overview action" });
    await user.keyboard("{Control>}k{/Control}");
    expect(await searchBox()).toHaveFocus();
  });

  it("works as ⌘K on a Mac", async () => {
    const { user } = renderApp("/");
    await screen.findByRole("button", { name: "Overview action" });
    await user.keyboard("{Meta>}k{/Meta}");
    expect(await searchBox()).toBeInTheDocument();
  });

  it("closes with Esc and gives focus back", async () => {
    const { user } = renderApp("/");
    const before = await screen.findByRole("button", { name: "Overview action" });
    before.focus();
    await user.keyboard("{Control>}k{/Control}");
    await searchBox();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(before).toHaveFocus();
  });

  it("shows a viewer only their own account", async () => {
    const { user } = renderApp("/", makeMe("viewer"));
    await screen.findByRole("button", { name: "Overview action" });
    await user.keyboard("{Control>}k{/Control}");
    await user.type(await searchBox(), "s");
    const options = within(screen.getByRole("listbox")).getAllByRole("option");
    expect(options.length).toBeGreaterThan(0);
    for (const option of options) expect(option).toHaveTextContent(/My account/);
    for (const option of options) expect(option.textContent).not.toMatch(/Reception|Sign-in security|Email server/);
  });
});
