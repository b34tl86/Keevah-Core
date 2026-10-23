import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, makeTenant, makeUser, renderPage } from "@/test/render";
import type { Me, User } from "@/types/api";
import { UsersPage } from "./UsersPage";

const STRONG_PASSWORD = "Correct-Horse-9";

const people: User[] = [
  makeUser({ id: 1, full_name: "Ada Admin", email: "admin@example.com", role: "admin" }),
  makeUser({ id: 2, full_name: "Vic Viewer", email: "vic@example.com", role: "viewer" }),
  makeUser({
    id: 3,
    full_name: "Ivy Inactive",
    email: "ivy@example.com",
    role: "viewer",
    is_active: false,
    last_login_at: null,
  }),
];

function mockUsers(users: User[] = people) {
  server.use(http.get("/api/users", () => HttpResponse.json(users)));
}

async function renderUsers({ me = makeMe("admin") }: { me?: Me } = {}) {
  const utils = renderPage(<UsersPage />, { path: "/users", me });
  await screen.findByRole("table", { name: "Users" });
  return utils;
}

async function openAddDialog(user: ReturnType<typeof renderPage>["user"]) {
  await user.click(screen.getByRole("button", { name: "Add user" }));
  return screen.findByRole("dialog", { name: "Add user" });
}

function rowFor(name: string) {
  return screen.getByRole("row", { name: new RegExp(name) });
}

describe("UsersPage list", () => {
  it("shows role badges, marks your own row and gives it no actions menu", async () => {
    mockUsers();
    await renderUsers();

    expect(screen.getByRole("heading", { level: 1, name: "Users" })).toBeInTheDocument();
    expect(screen.getByText("People who can sign in for Acme Corp.")).toBeInTheDocument();

    const own = rowFor("Ada Admin");
    expect(within(own).getByText("(you)")).toBeInTheDocument();
    expect(within(own).getByText("Admin")).toBeInTheDocument();
    expect(within(own).queryByRole("button")).not.toBeInTheDocument();
    expect(within(own).getByText("You can't change your own account here")).toBeInTheDocument();

    const vic = rowFor("Vic Viewer");
    expect(within(vic).getByText("Viewer")).toBeInTheDocument();
    expect(within(vic).getByText("Active")).toBeInTheDocument();
    expect(within(vic).queryByText("(you)")).not.toBeInTheDocument();
    expect(within(vic).getByRole("button", { name: "Actions for Vic Viewer" })).toBeInTheDocument();

    const ivy = rowFor("Ivy Inactive");
    expect(within(ivy).getByText("Inactive")).toBeInTheDocument();
    expect(within(ivy).getByText("Never")).toBeInTheDocument();
  });

  it("filters rows by search text and can clear the search", async () => {
    mockUsers();
    const { user } = await renderUsers();
    const search = screen.getByRole("searchbox", { name: "Search users" });

    await user.type(search, "VIC@");
    expect(rowFor("Vic Viewer")).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Ada Admin/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Ivy Inactive/ })).not.toBeInTheDocument();
    expect(screen.getByText("1 of 3 users")).toBeInTheDocument();

    await user.clear(search);
    await user.type(search, "nobody");
    expect(screen.getByText("No users match")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear search" }));
    expect(screen.getAllByRole("row")).toHaveLength(4); // header + 3
    expect(search).toHaveValue("");
    expect(search).toHaveFocus();
  });

  it("filters by status", async () => {
    mockUsers();
    const { user } = await renderUsers();
    await user.click(screen.getByRole("combobox", { name: "Filter by status" }));
    await user.click(await screen.findByRole("option", { name: "Inactive" }));
    expect(rowFor("Ivy Inactive")).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Vic Viewer/ })).not.toBeInTheDocument();
    expect(screen.getByText("1 of 3 users")).toBeInTheDocument();
  });

  it("sorts by last sign-in with never-signed-in users last in both directions", async () => {
    mockUsers([
      ...people,
      makeUser({ id: 4, full_name: "Earl Early", email: "earl@example.com", last_login_at: "2026-01-01T00:00:00" }),
    ]);
    const { user } = await renderUsers();
    const names = () =>
      screen
        .getAllByRole("row")
        .slice(1)
        .map((row) => within(row).getAllByRole("cell")[0]?.textContent);
    const header = screen.getByRole("columnheader", { name: /Last sign-in/ });
    expect(header).toHaveAttribute("aria-sort", "none");

    await user.click(within(header).getByRole("button", { name: /Last sign-in/ }));
    expect(header).toHaveAttribute("aria-sort", "ascending");
    expect(names().at(-1)).toContain("Ivy Inactive");
    expect(names()[0]).toContain("Earl Early");

    await user.click(within(header).getByRole("button", { name: /Last sign-in/ }));
    expect(header).toHaveAttribute("aria-sort", "descending");
    expect(names().at(-1)).toContain("Ivy Inactive");
    expect(names()[0]).not.toContain("Earl Early");
    expect(screen.getByRole("columnheader", { name: /Name/ })).toHaveAttribute("aria-sort", "none");
  });

  it("shows a retryable error when the list fails to load", async () => {
    server.use(http.get("/api/users", () => HttpResponse.json({ detail: "Boom" }, { status: 500 })));
    renderPage(<UsersPage />, { path: "/users" });
    expect(await screen.findByText("Couldn't load users")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("UserDialog as an admin", () => {
  it("never offers the Super admin role", async () => {
    mockUsers();
    const { user } = await renderUsers();

    await user.click(screen.getByRole("combobox", { name: "Filter by role" }));
    expect((await screen.findAllByRole("option")).map((o) => o.textContent)).toEqual(["All roles", "Admin", "Viewer"]);
    await user.keyboard("{Escape}");

    const dialog = await openAddDialog(user);
    expect(within(dialog).queryByRole("combobox", { name: "Organisation" })).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("combobox", { name: "Role" }));
    const options = await screen.findAllByRole("option");
    expect(options).toHaveLength(2);
    expect(screen.getByRole("option", { name: /^Admin/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /^Viewer/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /super admin/i })).not.toBeInTheDocument();
  });

  it("blocks a weak password client-side and the checklist shows what's missing", async () => {
    mockUsers();
    let posted = false;
    server.use(
      http.post("/api/users", () => {
        posted = true;
        return HttpResponse.json(makeUser(), { status: 201 });
      }),
    );
    const { user } = await renderUsers();
    const dialog = await openAddDialog(user);

    await user.type(within(dialog).getByLabelText("Full name"), "New Person");
    await user.type(within(dialog).getByLabelText("Work email"), "new@example.com");
    const password = within(dialog).getByLabelText("Password");
    await user.type(password, "weakpass");
    await user.click(within(dialog).getByRole("button", { name: "Add user" }));

    expect(
      await within(dialog).findByText("Password needs at least 12 characters, an uppercase letter, a number and a symbol."),
    ).toBeInTheDocument();
    expect(password).toHaveAttribute("aria-invalid", "true");
    expect(password).toHaveFocus();
    const rules = within(within(dialog).getByRole("list", { name: "Password requirements" })).getAllByRole("listitem");
    expect(rules.map((li) => li.textContent)).toEqual([
      "12+ characters (not met)",
      "An uppercase letter (not met)",
      "A lowercase letter (met)",
      "A number (not met)",
      "A symbol (not met)",
    ]);
    expect(posted).toBe(false);

    await user.type(password, "W9!xyz");
    expect(rules.map((li) => li.textContent)).toEqual([
      "12+ characters (met)",
      "An uppercase letter (met)",
      "A lowercase letter (met)",
      "A number (met)",
      "A symbol (met)",
    ]);
    await waitFor(() => expect(password).toHaveAttribute("aria-invalid", "false"));
  });

  it("shows a duplicate email (409) on the email field", async () => {
    mockUsers();
    server.use(
      http.post("/api/users", () =>
        HttpResponse.json({ detail: "A user with this email already exists" }, { status: 409 }),
      ),
    );
    const { user } = await renderUsers();
    const dialog = await openAddDialog(user);

    await user.type(within(dialog).getByLabelText("Full name"), "Vic Again");
    const email = within(dialog).getByLabelText("Work email");
    await user.type(email, "vic@example.com");
    await user.type(within(dialog).getByLabelText("Password"), STRONG_PASSWORD);
    await user.click(within(dialog).getByRole("button", { name: "Add user" }));

    expect(await within(dialog).findByText("A user with this email address already exists.")).toBeInTheDocument();
    expect(email).toHaveAttribute("aria-invalid", "true");
    expect(email).toHaveFocus();
    expect(screen.getByRole("dialog", { name: "Add user" })).toBeInTheDocument();
  });

  it("maps 422 field errors onto the form and focuses the first", async () => {
    mockUsers();
    server.use(
      http.post("/api/users", () =>
        HttpResponse.json(
          {
            detail: [
              { loc: ["body", "password"], msg: "Value error, Password must contain a digit" },
              { loc: ["body", "full_name"], msg: "String should have at most 200 characters" },
            ],
          },
          { status: 422 },
        ),
      ),
    );
    const { user } = await renderUsers();
    const dialog = await openAddDialog(user);
    await user.type(within(dialog).getByLabelText("Full name"), "New Person");
    await user.type(within(dialog).getByLabelText("Work email"), "new@example.com");
    await user.type(within(dialog).getByLabelText("Password"), STRONG_PASSWORD);
    await user.click(within(dialog).getByRole("button", { name: "Add user" }));

    expect(await within(dialog).findByText("String should have at most 200 characters")).toBeInTheDocument();
    expect(within(dialog).getByText("Password must contain a digit")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Full name")).toHaveFocus();
    // Every error mapped to a field, so there's no form-level banner.
    expect(within(dialog).queryByText("Please fix the highlighted fields.")).not.toBeInTheDocument();
    expect(within(dialog).queryByText(/^Full name:/)).not.toBeInTheDocument();
  });

  it("creates a user with the right body, closes and returns focus", async () => {
    mockUsers();
    let body: unknown;
    server.use(
      http.post("/api/users", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeUser({ id: 9, full_name: "New Person", role: "admin" }), { status: 201 });
      }),
    );
    const { user } = await renderUsers();
    const dialog = await openAddDialog(user);

    await user.type(within(dialog).getByLabelText("Full name"), "  New Person ");
    await user.type(within(dialog).getByLabelText("Work email"), "new@example.com");
    await user.click(within(dialog).getByRole("combobox", { name: "Role" }));
    await user.click(await screen.findByRole("option", { name: /^Admin/ }));
    await user.type(within(dialog).getByLabelText("Password"), STRONG_PASSWORD);
    await user.click(within(dialog).getByRole("button", { name: "Add user" }));

    expect(await screen.findByText("User added")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(body).toEqual({
      email: "new@example.com",
      password: STRONG_PASSWORD,
      full_name: "New Person",
      role: "admin",
    });
    await waitFor(() => expect(screen.getByRole("button", { name: "Add user" })).toHaveFocus());
  });

  it("starts with a fresh form every time it opens", async () => {
    mockUsers();
    const { user } = await renderUsers();

    let dialog = await openAddDialog(user);
    await user.type(within(dialog).getByLabelText("Full name"), "Half-typed");
    await user.type(within(dialog).getByLabelText("Password"), "abc");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Actions for Vic Viewer" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    dialog = await screen.findByRole("dialog", { name: "Edit Vic Viewer" });
    expect(within(dialog).getByLabelText("Full name")).toHaveValue("Vic Viewer");
    expect(within(dialog).getByLabelText("Work email")).toHaveAttribute("readonly");
    expect(within(dialog).getByText("Email addresses can't be changed.")).toBeInTheDocument();
    expect(within(dialog).getByText("Leave blank to keep the current password.")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    dialog = await openAddDialog(user);
    expect(within(dialog).getByLabelText("Full name")).toHaveValue("");
    expect(within(dialog).getByLabelText("Work email")).toHaveValue("");
    expect(within(dialog).getByLabelText("Password")).toHaveValue("");
  });

  it("edits without sending a blank password, and shows a refused change as a form error", async () => {
    mockUsers();
    const bodies: unknown[] = [];
    server.use(
      http.put("/api/users/:id", async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? HttpResponse.json({ detail: "Admins cannot grant super-admin" }, { status: 403 })
          : HttpResponse.json(makeUser({ full_name: "Victor Viewer" }));
      }),
    );
    const { user } = await renderUsers();
    await user.click(screen.getByRole("button", { name: "Actions for Vic Viewer" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Vic Viewer" });

    const name = within(dialog).getByLabelText("Full name");
    await user.clear(name);
    await user.type(name, "Victor Viewer");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(await within(dialog).findByText("Admins cannot grant super-admin")).toBeInTheDocument();
    expect(bodies[0]).toEqual({ full_name: "Victor Viewer", role: "viewer" });

    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Changes saved")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole("button", { name: "Actions for Vic Viewer" })).toHaveFocus());
  });
});

describe("UserDialog as a super admin", () => {
  it("shows organisations and requires one for non-super roles", async () => {
    mockUsers([
      makeUser({ id: 1, full_name: "Sam Super", email: "super@example.com", role: "super_admin", tenant_id: null }),
      makeUser({ id: 2, full_name: "Vic Viewer", email: "vic@example.com", tenant_id: 7 }),
    ]);
    let body: unknown;
    server.use(
      http.get("/api/tenants", () =>
        HttpResponse.json([makeTenant(), makeTenant({ id: 8, name: "Dormant Ltd", subdomain: "dormant", is_active: false })]),
      ),
      http.post("/api/users", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeUser({ id: 9 }), { status: 201 });
      }),
    );
    const { user } = await renderUsers({ me: makeMe("super_admin") });

    expect(within(rowFor("Sam Super")).getByText("Platform")).toBeInTheDocument();
    expect(await within(rowFor("Vic Viewer")).findByText("Acme Corp")).toBeInTheDocument();

    const dialog = await openAddDialog(user);
    await user.type(within(dialog).getByLabelText("Full name"), "Olive Org");
    await user.type(within(dialog).getByLabelText("Work email"), "olive@example.com");
    await user.type(within(dialog).getByLabelText("Password"), STRONG_PASSWORD);
    await user.click(within(dialog).getByRole("button", { name: "Add user" }));
    expect(await within(dialog).findByText("Choose an organisation.")).toBeInTheDocument();
    expect(body).toBeUndefined();

    const org = within(dialog).getByRole("combobox", { name: "Organisation" });
    await user.click(org);
    expect(screen.queryByRole("option", { name: "Dormant Ltd" })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("option", { name: "Acme Corp" }));

    // Switching to Super admin hides the organisation; switching back keeps the choice.
    await user.click(within(dialog).getByRole("combobox", { name: "Role" }));
    await user.click(await screen.findByRole("option", { name: /^Super admin/ }));
    expect(within(dialog).queryByRole("combobox", { name: "Organisation" })).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("combobox", { name: "Role" }));
    await user.click(await screen.findByRole("option", { name: /^Viewer/ }));

    await user.click(within(dialog).getByRole("button", { name: "Add user" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(body).toEqual({
      email: "olive@example.com",
      password: STRONG_PASSWORD,
      full_name: "Olive Org",
      role: "viewer",
      tenant_id: 7,
    });
  });
});

describe("Deactivate and reactivate", () => {
  it("asks before deactivating: Cancel sends nothing, Deactivate sends DELETE", async () => {
    mockUsers();
    const deleted: string[] = [];
    server.use(
      http.delete("/api/users/:id", ({ params }) => {
        deleted.push(String(params.id));
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = await renderUsers();
    const trigger = screen.getByRole("button", { name: "Actions for Vic Viewer" });

    await user.click(trigger);
    await user.click(await screen.findByRole("menuitem", { name: "Deactivate" }));
    let confirm = await screen.findByRole("alertdialog", { name: "Deactivate Vic Viewer?" });
    expect(
      within(confirm).getByText("They'll be signed out straight away and can't sign in until they're reactivated."),
    ).toBeInTheDocument();
    await user.click(within(confirm).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(deleted).toEqual([]);
    await waitFor(() => expect(trigger).toHaveFocus());

    await user.click(trigger);
    await user.click(await screen.findByRole("menuitem", { name: "Deactivate" }));
    confirm = await screen.findByRole("alertdialog", { name: "Deactivate Vic Viewer?" });
    await user.click(within(confirm).getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText("Vic Viewer deactivated")).toBeInTheDocument();
    expect(deleted).toEqual(["2"]);
  });

  it("reactivates without asking, with PUT {is_active: true}", async () => {
    mockUsers();
    const calls: Array<{ id: string; body: unknown }> = [];
    server.use(
      http.put("/api/users/:id", async ({ params, request }) => {
        calls.push({ id: String(params.id), body: await request.json() });
        return HttpResponse.json(makeUser({ id: 3, is_active: true }));
      }),
    );
    const { user } = await renderUsers();

    await user.click(screen.getByRole("button", { name: "Actions for Ivy Inactive" }));
    expect(screen.queryByRole("menuitem", { name: "Deactivate" })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("menuitem", { name: "Reactivate" }));

    expect(await screen.findByText("Ivy Inactive reactivated")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(calls).toEqual([{ id: "3", body: { is_active: true } }]);
  });
});
