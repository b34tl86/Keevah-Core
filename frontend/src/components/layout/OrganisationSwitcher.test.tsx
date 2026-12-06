import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { Outlet } from "react-router";
import { ACTIVE_ORG_KEY } from "@/auth/active-org";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import { OrganisationSwitcher } from "./OrganisationSwitcher";

const harbourline = { tenant_id: 7, tenant_name: "Harbourline Logistics", role: "owner" as const, role_name: "Owner", time_zone: "Asia/Dubai", extension: null };
const bluebay = { tenant_id: 11, tenant_name: "Bluebay Clinic", role: "staff" as const, role_name: "Staff", time_zone: "Europe/London", extension: null };

function meIn(memberships: Me["memberships"], activeId = 7): Me {
  const me = makeMe("owner");
  const active = memberships.find((m) => m.tenant_id === activeId)!;
  return { ...me, memberships, active: { ...active, capabilities: me.active!.capabilities, departments: null, appointments_enabled: true, branding: null } };
}

const routes = [
  {
    element: (
      <>
        <OrganisationSwitcher />
        <Outlet />
      </>
    ),
    children: [
      { path: "/", element: <p>Overview</p> },
      { path: "/call-logs", element: <p>Call logs</p> },
    ],
  },
];

describe("OrganisationSwitcher", () => {
  it("is plain text for someone in one organisation", async () => {
    renderRoutes(routes, { path: "/call-logs", me: meIn([harbourline]) });
    expect(await screen.findByText("Harbourline Logistics")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Harbourline Logistics/ })).toBeNull();
  });

  it("switches organisation, clears cached pages and opens the overview", async () => {
    let meTenant: string | null = null;
    server.use(
      http.get("/auth/me", ({ request }) => {
        meTenant = new URL(request.url).searchParams.get("tenant_id");
        return HttpResponse.json(meIn([bluebay, harbourline], 11));
      }),
    );
    const { user, router, queryClient } = renderRoutes(routes, { path: "/call-logs", me: meIn([bluebay, harbourline]) });
    queryClient.setQueryData(["call-logs", "list"], { items: [] });

    await user.click(screen.getByRole("button", { name: /Harbourline Logistics/ }));
    expect(screen.getByRole("menuitem", { name: /Harbourline Logistics/ })).toHaveTextContent("Owner");
    await user.click(screen.getByRole("menuitem", { name: /Bluebay Clinic/ }));

    expect(sessionStorage.getItem(ACTIVE_ORG_KEY)).toBe("11");
    expect(queryClient.getQueryCache().findAll({ queryKey: ["call-logs"] })).toHaveLength(0);
    await waitFor(() => expect(meTenant).toBe("11"));
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(await screen.findByRole("button", { name: /Bluebay Clinic/ })).toBeInTheDocument();
    expect(sessionStorage.getItem(ACTIVE_ORG_KEY)).toBe("11");
  });

  it("shows an operator nothing on platform pages", () => {
    renderRoutes(routes, { path: "/", me: makeMe("super_admin") });
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("a long organisation name", () => {
  it("is cut short with an ellipsis inside a shrinkable button", async () => {
    const me = meIn([harbourline, bluebay]);
    renderRoutes([{ path: "*", element: <OrganisationSwitcher /> }], { me });
    const button = await screen.findByRole("button", { name: /switch organisation/ });
    expect(button).toHaveClass("min-w-0");
    expect(screen.getByText("Harbourline Logistics")).toHaveClass("truncate");
  });
});
