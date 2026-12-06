import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { makeMe, renderRoutes } from "@/test/render";
import { AppShell } from "./AppShell";

function branded() {
  const me = makeMe("owner");
  me.active = {
    ...me.active!,
    branding: {
      color_light: null,
      color_dark: null,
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
