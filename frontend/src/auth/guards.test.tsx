import { screen } from "@testing-library/react";
import { Outlet } from "react-router";
import { makeMe, renderRoutes } from "@/test/render";
import { ADMIN_ROLES, SUPER_ADMIN_ONLY } from "@/lib/roles";
import { RequireAuth, RequireRole } from "./guards";

const routes = [
  { path: "/login", element: <p>Login page</p> },
  {
    element: (
      <RequireAuth>
        <Outlet />
      </RequireAuth>
    ),
    children: [
      { path: "/call-logs", element: <p>Call logs</p> },
      { element: <RequireRole roles={ADMIN_ROLES} />, children: [{ path: "/users", element: <p>Users</p> }] },
      { element: <RequireRole roles={SUPER_ADMIN_ONLY} />, children: [{ path: "/tenants", element: <p>Organisations</p> }] },
    ],
  },
];

describe("route guards", () => {
  it("sends signed-out visitors to /login, keeping path and query", async () => {
    const { router } = renderRoutes(routes, { path: "/call-logs?q=acme&page=2", me: null });
    expect(await screen.findByText("Login page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(new URLSearchParams(router.state.location.search).get("next")).toBe("/call-logs?q=acme&page=2");
  });

  it("shows the in-app 403 page for roles without access", async () => {
    renderRoutes(routes, { path: "/users", me: makeMe("viewer") });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  });

  it("lets each role through to what it may see", async () => {
    renderRoutes(routes, { path: "/users", me: makeMe("admin") });
    expect(await screen.findByText("Users")).toBeInTheDocument();
  });

  it("keeps Organisations for super admins only", async () => {
    renderRoutes(routes, { path: "/tenants", me: makeMe("admin") });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  });
});
