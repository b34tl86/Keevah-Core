import { screen } from "@testing-library/react";
import { routes as appRoutes } from "@/router";
import { makeMe, renderRoutes } from "@/test/render";
import { ReportsPage } from "./ReportsPage";
import { mockCatalog, mockShell } from "./test-utils";

const open = () => renderRoutes([{ path: "/reports", element: <ReportsPage /> }], { path: "/reports", me: makeMe("manager") });

it("lists the four reports, each a link with its description", async () => {
  const asked = mockCatalog();
  open();
  expect(await screen.findByRole("link", { name: /Department summary.*Calls and outcomes by department/ })).toHaveAttribute("href", "/reports/department_summary");
  expect(screen.getAllByRole("link").map((a) => a.getAttribute("href")))
    .toEqual(["/reports/department_summary", "/reports/messages_and_missed", "/reports/put_through", "/reports/call_detail"]);
  expect(screen.getByRole("heading", { level: 1, name: "Reports" })).toBeInTheDocument();
  expect(asked[0]!.get("tenant_id")).toBe("7");
});
it("says when the list couldn't load, and tries again", async () => {
  mockCatalog({ status: 500 });
  const { user } = open();
  expect(await screen.findByText("Couldn't load the reports")).toBeInTheDocument();
  mockCatalog();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: /Call detail/ })).toBeInTheDocument();
});
it("is reached through the app's lazy route for a manager", async () => {
  mockCatalog(); mockShell();
  renderRoutes(appRoutes, { me: makeMe("manager"), path: "/reports" });
  expect(await screen.findByRole("heading", { level: 1, name: "Reports" })).toBeInTheDocument();
});
it("is closed to someone without reports.view, and asks for nothing", async () => {
  const asked = mockCatalog(); mockShell();
  renderRoutes(appRoutes, { me: makeMe("staff"), path: "/reports" });
  expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Reports" })).not.toBeInTheDocument();
  expect(asked).toEqual([]);
});
