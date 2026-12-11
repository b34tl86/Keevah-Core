import { screen } from "@testing-library/react";
import { Outlet } from "react-router";
import { makeMe, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import { RequireAuth, RequireCap, RequireRole } from "./guards";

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
      { element: <RequireCap cap="members.view" />, children: [{ path: "/users", element: <p>Users</p> }] },
      { element: <RequireRole />, children: [{ path: "/tenants", element: <p>Organisations</p> }] },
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

  it("RequireRole lets operators through only", async () => {
    renderRoutes(routes, { path: "/tenants", me: makeMe("owner") });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  });
});

const capRoutes = [
  { path: "/audit", element: <RequireCap cap="audit.view"><p>Audit log</p></RequireCap> },
  { path: "/settings", element: <RequireCap cap={["members.view", "settings.view"]}><p>Settings</p></RequireCap> },
];

describe("RequireCap", () => {
  it("shows the 403 page without any listed capability", async () => {
    renderRoutes(capRoutes, { path: "/audit", me: makeMe("manager") });
    expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  });

  it("passes on any one of them", async () => {
    renderRoutes(capRoutes, { path: "/settings", me: makeMe("manager") });
    expect(await screen.findByText("Settings")).toBeInTheDocument();
  });

  it("lets operators through", async () => {
    renderRoutes(capRoutes, { path: "/audit", me: makeMe("super_admin") });
    expect(await screen.findByText("Audit log")).toBeInTheDocument();
  });
});

describe("RequireCap with Appointments switched off", () => {
  const appointmentRoutes = [
    { path: "/appointments", element: <RequireCap cap="appointments.view"><p>Appointments</p></RequireCap> },
    { path: "/audit", element: <RequireCap cap="audit.view"><p>Audit log</p></RequireCap> },
  ];
  const off = (me: Me): Me => (me.active ? { ...me, active: { ...me.active, appointments_enabled: false } } : me);

  it.each(["owner", "super_admin"] as const)("tells %s the organisation doesn't have it", async (role) => {
    const me = makeMe(role);
    renderRoutes(appointmentRoutes, { path: "/appointments", me: off(role === "super_admin" ? { ...me, active: makeMe("owner").active } : me) });
    expect(await screen.findByText("Appointments isn't turned on for this organisation.")).toBeInTheDocument();
    expect(screen.queryByText(/Your role doesn't include/)).not.toBeInTheDocument();
    expect(screen.queryByText("Appointments", { selector: "p" })).not.toBeInTheDocument();
  });

  it("keeps the role wording for a permission the person lacks", async () => {
    renderRoutes(appointmentRoutes, { path: "/appointments", me: makeMe("staff") });
    expect(await screen.findByText(/Your role doesn't include access to this area/)).toBeInTheDocument();
    renderRoutes(appointmentRoutes, { path: "/audit", me: off(makeMe("manager")) });
    expect((await screen.findAllByText(/Your role doesn't include access to this area/)).length).toBeGreaterThan(0);
  });
});

describe("an expired session after a branded sign-in", () => {
  afterEach(() => localStorage.clear());
  it("goes back to /o/<short> with next", async () => {
    localStorage.setItem("ng:brand:last", JSON.stringify({ v: 2, tenantId: null, look: null, signin: "acme" }));
    const { router } = renderRoutes([{ path: "/o/:short", element: <p>Branded page</p> }, ...routes], { path: "/call-logs?q=1", me: null });
    expect(await screen.findByText("Branded page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/o/acme");
    expect(new URLSearchParams(router.state.location.search).get("next")).toBe("/call-logs?q=1");
  });
});
