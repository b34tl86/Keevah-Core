// Issue #17: Settings → Roles & permissions.
import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { withCaps } from "@/test/caps";
import { server } from "@/test/msw";
import { makeMe, renderRoutes } from "@/test/render";
import { builtinRoles, customRole, mockRoles, ROLE_IDS } from "@/test/roles";
import type { Me, RoleDef, RoleInput } from "@/types/api";
import { NOT_YOURS } from "./givable";
import { RolesPage } from "./RolesPage";

const routes: RouteObject[] = [{ path: "/settings/roles", element: <RolesPage /> }];

function mockApi(roles: RoleDef[] = [...builtinRoles(), customRole({ member_count: 0 })]) {
  const created: RoleInput[] = [];
  const patched: Array<Partial<RoleInput>> = [];
  const deleted: number[] = [];
  const duplicated: number[] = [];
  mockRoles(roles);
  server.use(
    http.post("/api/roles", async ({ request }) => {
      const body = (await request.json()) as RoleInput;
      created.push(body);
      return HttpResponse.json(customRole({ id: 30, name: body.name, caps: body.caps }), { status: 201 });
    }),
    http.patch("/api/roles/:id", async ({ request }) => {
      const body = (await request.json()) as Partial<RoleInput>;
      patched.push(body);
      return HttpResponse.json(customRole(body as Partial<RoleDef>));
    }),
    http.delete("/api/roles/:id", ({ params }) => {
      deleted.push(Number(params.id));
      return new HttpResponse(null, { status: 204 });
    }),
    http.post("/api/roles/:id/duplicate", ({ params }) => {
      duplicated.push(Number(params.id));
      return HttpResponse.json(customRole({ id: 31, name: "Staff (copy)" }), { status: 201 });
    }),
  );
  return { created, patched, deleted, duplicated };
}

const render = (me: Me = makeMe("admin")) => renderRoutes(routes, { path: "/settings/roles", me });

describe("RolesPage", () => {
  it("lists the roles, marks the built-ins and counts their people", async () => {
    mockApi([...builtinRoles(), customRole({ member_count: 3 })]);
    render();
    const row = within(await screen.findByRole("row", { name: /Receptionist/ }));
    expect(row.getByText("Built-in")).toBeInTheDocument();
    const custom = within(screen.getByRole("row", { name: /Front desk/ }));
    expect(custom.queryByText("Built-in")).toBeNull();
    expect(custom.getByText("3")).toBeInTheDocument();
    expect(custom.getByRole("button", { name: "Edit Front desk" })).toBeInTheDocument();
  });

  it("shows a built-in read only, with Duplicate", async () => {
    const { duplicated } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "View Staff" }));
    const dialog = await screen.findByRole("dialog", { name: "Staff" });
    expect(within(dialog).getByText(/Built-in roles can't be changed/)).toBeInTheDocument();
    expect(await within(dialog).findByRole("checkbox", { name: "View call logs and messages" })).toBeDisabled();
    expect(within(dialog).queryByRole("button", { name: "Save" })).toBeNull();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    await user.click(screen.getByRole("button", { name: "More actions for Staff" }));
    expect(screen.queryByRole("menuitem", { name: "Delete" })).toBeNull();
    await user.click(await screen.findByRole("menuitem", { name: "Duplicate" }));
    await waitFor(() => expect(duplicated).toEqual([ROLE_IDS.staff]));
  });

  it("creates a role from a template", async () => {
    const { created } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "New role" }));
    const dialog = await screen.findByRole("dialog", { name: "New role" });
    await user.selectOptions(within(dialog).getByLabelText("Start from"), "Receptionist");
    expect(await within(dialog).findByRole("checkbox", { name: "Take a call to their own phone" })).toBeChecked();
    await user.type(within(dialog).getByLabelText("Name"), "Front desk nights");
    await user.click(within(dialog).getByRole("checkbox", { name: "Export call logs" }));
    await user.click(within(dialog).getByRole("button", { name: "Create role" }));
    await waitFor(() => expect(created).toHaveLength(1));
    expect(created[0]!.name).toBe("Front desk nights");
    expect(created[0]!.caps).toEqual(
      ["appointments.view", "calls.block", "calls.export", "calls.mark_returned", "calls.meetings", "calls.take", "calls.take_over", "calls.transcripts", "calls.view", "contacts.view", "dashboard.view", "guide.ask", "guide.view"],
    );
  });

  it("searches the permissions and pages through them, keeping what's ticked", async () => {
    const { patched, created } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Edit Front desk" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Front desk" });
    await within(dialog).findByRole("checkbox", { name: "View call logs and messages" });
    expect(within(dialog).getAllByRole("checkbox")).toHaveLength(10);

    await user.click(within(dialog).getByRole("button", { name: "Next" }));
    expect(within(dialog).queryByRole("checkbox", { name: "View call logs and messages" })).toBeNull();
    expect(patched).toEqual([]); // changing page saves nothing

    const search = within(dialog).getByLabelText("Search permissions");
    await user.type(search, "transcripts{Enter}");
    await user.click(within(dialog).getByRole("checkbox", { name: "Read transcripts" }));
    await user.clear(search);
    await user.type(search, "zzzz");
    expect(within(dialog).getByText("No permissions match.")).toBeInTheDocument();
    expect(within(dialog).queryByRole("checkbox")).toBeNull();

    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patched).toEqual([{ caps: ["calls.transcripts", "calls.view", "dashboard.view"] }]));
    expect(created).toEqual([]);
  });

  it("asks for a name", async () => {
    const { created } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "New role" }));
    const dialog = await screen.findByRole("dialog", { name: "New role" });
    await user.click(within(dialog).getByRole("button", { name: "Create role" }));
    expect(await within(dialog).findByText("Give the role a name.")).toBeInTheDocument();
    expect(created).toEqual([]);
  });

  it("won't let someone tick a permission they don't have, and says why", async () => {
    mockApi();
    const lead = withCaps(makeMe("manager"), { add: ["roles.manage", "members.view"] });
    const { user } = render(lead);
    await user.click(await screen.findByRole("button", { name: "New role" }));
    const dialog = await screen.findByRole("dialog", { name: "New role" });
    await user.type(await within(dialog).findByLabelText("Search permissions"), "view usage");
    const usage = within(dialog).getByRole("checkbox", { name: "View usage" });
    expect(usage).toBeDisabled();
    expect(usage).toHaveAccessibleDescription(expect.stringContaining(NOT_YOURS));
    await user.clear(within(dialog).getByLabelText("Search permissions"));
    expect(within(dialog).getByRole("checkbox", { name: "View call logs and messages" })).toBeEnabled();
    await user.type(within(dialog).getByLabelText("Search permissions"), "view usage");
    // A template's permissions they don't hold are left out, and that's said.
    await user.selectOptions(within(dialog).getByLabelText("Start from"), "Admin");
    expect(within(dialog).getByText(/aren't yours to give, so they're left out/)).toBeInTheDocument();
    expect(within(dialog).getByRole("checkbox", { name: "View usage" })).not.toBeChecked();
  });

  it("edits one of the organisation's own roles", async () => {
    const { patched } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Edit Front desk" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Front desk" });
    await user.click(await within(dialog).findByRole("checkbox", { name: "Read transcripts" }));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patched).toEqual([{ caps: ["calls.transcripts", "calls.view", "dashboard.view"] }]));
  });

  it("won't delete a role someone has", async () => {
    const { deleted } = mockApi([...builtinRoles(), customRole({ member_count: 2 })]);
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "More actions for Front desk" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    expect(await screen.findByText("Move its 2 people to another role first.")).toBeInTheDocument();
    expect(deleted).toEqual([]);
  });

  it("deletes an unused role after asking", async () => {
    const { deleted } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "More actions for Front desk" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    await user.click(await screen.findByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleted).toEqual([20]));
  });
});
