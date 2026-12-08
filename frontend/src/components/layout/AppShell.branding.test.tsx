import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import { AppShell } from "./AppShell";

function branded() {
  const me = makeMe("owner");
  me.active = {
    ...me.active!,
    branding: {
      color_light: null,
      color_dark: null,
      color_sidebar: null,
      theme: "keevah",
      accent_light: null,
      accent_dark: null,
      font: "fira_sans",
      font_faces: [],
      logo_light_url: "/l.png?tenant_id=7&v=1",
      logo_dark_url: null,
    },
  };
  return me;
}

describe("AppShell logo", () => {
  it("shows the logo in the top bar at every width, even with the sidebar collapsed", async () => {
    renderRoutes(
      [
        {
          element: <AppShell />,
          children: [{ path: "/", element: <p>Page body</p> }],
        },
      ],
      { path: "/", me: branded() },
    );
    await screen.findByText("Page body");
    const header = screen.getByRole("banner");
    const img = within(header).getByAltText("Acme Corp");
    expect(img).toHaveAttribute("src", "/l.png?tenant_id=7&v=1");
    expect(img.className).not.toMatch(/(^|\s)(md|lg|sm):hidden/);
    await userEvent.click(
      screen.getByRole("button", { name: "Toggle navigation" }),
    );
    expect(
      within(screen.getByRole("banner")).getByAltText("Acme Corp"),
    ).toBeInTheDocument();
  });
});

describe("AppShell sidebar logo (a dark surface in both themes)", () => {
  function render(logos: { logo_light_url: string | null; logo_dark_url: string | null }) {
    const me = branded();
    me.active = { ...me.active!, branding: { ...me.active!.branding!, ...logos } };
    renderRoutes([{ element: <AppShell />, children: [{ path: "/", element: <p>Page body</p> }] }], { path: "/", me });
  }
  const sidebar = () => document.querySelector<HTMLElement>("[data-slot=sidebar-header]")!;

  it("shows the dark-background logo in the sidebar, in place of the Keevah wordmark", async () => {
    render({ logo_light_url: "/l.png?tenant_id=7&v=1", logo_dark_url: "/d.png?tenant_id=7&v=1" });
    await screen.findByText("Page body");
    const nav = within(sidebar());
    const img = nav.getByAltText("Acme Corp");
    expect(img).toHaveAttribute("src", "/d.png?tenant_id=7&v=1");
    expect(img).not.toHaveClass("bg-white");
    expect(nav.queryByText("AI Receptionist")).not.toBeInTheDocument();
  });

  it("puts the light logo on a light plate in the sidebar when there is no dark one", async () => {
    render({ logo_light_url: "/l.png?tenant_id=7&v=1", logo_dark_url: null });
    await screen.findByText("Page body");
    const img = within(sidebar()).getByAltText("Acme Corp");
    expect(img).toHaveAttribute("src", "/l.png?tenant_id=7&v=1");
    expect(img).toHaveClass("bg-white"); // in both themes, not only dark:
  });
});

describe("AppShell for an operator", () => {
  const style = () => document.getElementById("org-brand");
  afterEach(() => {
    style()?.remove();
    localStorage.clear();
  });

  function operatorView(path: string) {
    const asked: Array<string | null> = [];
    server.use(
      http.get("/auth/me", ({ request }) => {
        const id = new URL(request.url).searchParams.get("tenant_id");
        asked.push(id);
        const me = makeMe("super_admin");
        if (id !== "7") return HttpResponse.json(me);
        const org = branded().active!;
        return HttpResponse.json({
          ...me,
          active: { ...org, branding: { ...org.branding!, color_light: "#1a5fb4", color_dark: "#78aeed", color_sidebar: "#164c90" } },
        });
      }),
    );
    const utils = renderRoutes(
      [
        {
          element: <AppShell />,
          children: [
            { path: "/", element: <p>Platform page</p> },
            { path: "/organisations/:tenantId", element: <p>Organisation page</p> },
            { path: "/settings/phone-system", element: <p>Settings page</p> },
          ],
        },
      ],
      { path, me: makeMe("super_admin") },
    );
    return { asked, ...utils };
  }

  it("wears the branding of the organisation in view, asked of /auth/me with its tenant_id", async () => {
    const { asked } = operatorView("/organisations/7");
    await screen.findByText("Organisation page");
    expect(await within(screen.getByRole("banner")).findByAltText("Acme Corp")).toHaveAttribute("src", "/l.png?tenant_id=7&v=1");
    expect(asked).toEqual(["7"]);
    await waitFor(() => expect(style()?.textContent).toContain("--sidebar:#164c90"));
  });

  it("names the organisation from ?tenant_id= on settings pages too", async () => {
    operatorView("/settings/phone-system?tenant_id=7");
    await screen.findByText("Settings page");
    expect(await within(screen.getByRole("banner")).findByAltText("Acme Corp")).toBeInTheDocument();
  });

  it("drops the branding on platform pages, and asks nothing there", async () => {
    const { asked, router } = operatorView("/organisations/7");
    await waitFor(() => expect(style()).not.toBeNull());
    await router.navigate("/");
    await screen.findByText("Platform page");
    await waitFor(() => expect(style()).toBeNull());
    expect(within(screen.getByRole("banner")).queryByRole("img")).not.toBeInTheDocument();
    expect(asked).toEqual(["7"]);
  });
});

describe("AppShell for a member", () => {
  it("never asks /auth/me again for branding: it comes with the member's own answer", async () => {
    let asked = 0;
    server.use(
      http.get("/auth/me", () => {
        asked += 1;
        return HttpResponse.json(branded());
      }),
    );
    renderRoutes([{ element: <AppShell />, children: [{ path: "/settings/x", element: <p>Page body</p> }] }], {
      path: "/settings/x?tenant_id=9",
      me: branded(),
    });
    await screen.findByText("Page body");
    expect(within(screen.getByRole("banner")).getByAltText("Acme Corp")).toBeInTheDocument();
    expect(asked).toBe(0);
  });
});
