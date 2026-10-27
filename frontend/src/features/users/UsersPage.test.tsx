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

/** What the sign-in options say: invites need the email server and the public address. */
function mockOptions(invites: boolean) {
  server.use(http.get("/auth/options", () => HttpResponse.json({ password_reset: invites, invites })));
}

function mockUsers(users: User[] = people) {
  mockOptions(false);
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

  it("says plainly whether each person has two-step sign-in on", async () => {
    mockUsers([
      makeUser({ id: 1, full_name: "Ada Admin", email: "admin@example.com", role: "admin", two_step_enabled: true }),
      makeUser({ id: 2, full_name: "Vic Viewer", email: "vic@example.com" }),
    ]);
    await renderUsers();

    expect(screen.getByRole("columnheader", { name: "Two-step" })).toBeInTheDocument();
    const cellUnder = (name: string) => {
      const index = screen.getAllByRole("columnheader").findIndex((th) => th.textContent === "Two-step");
      return within(rowFor(name)).getAllByRole("cell")[index];
    };
    expect(cellUnder("Ada Admin")).toHaveTextContent(/^On$/);
    expect(cellUnder("Vic Viewer")).toHaveTextContent(/^Off$/);
    expect(cellUnder("Vic Viewer")).toHaveClass("text-muted-foreground");
    expect(cellUnder("Ada Admin")).not.toHaveClass("text-muted-foreground");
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

  it("shows a duplicate email (409, with the full stop) on the email field", async () => {
    mockUsers();
    server.use(
      http.post("/api/users", () =>
        HttpResponse.json({ detail: "A user with this email already exists." }, { status: 409 }),
      ),
    );
    const { user } = await renderUsers();
    const dialog = await openAddDialog(user);
    await user.type(within(dialog).getByLabelText("Full name"), "Vic Again");
    await user.type(within(dialog).getByLabelText("Work email"), "vic@example.com");
    await user.type(within(dialog).getByLabelText("Password"), STRONG_PASSWORD);
    await user.click(within(dialog).getByRole("button", { name: "Add user" }));
    expect(await within(dialog).findByText("A user with this email address already exists.")).toBeInTheDocument();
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
      phone: null,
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
    expect(within(dialog).getByLabelText("Work email")).not.toHaveAttribute("readonly");
    expect(within(dialog).getByLabelText("Work email")).toHaveAccessibleDescription(
      "Changing it signs them out everywhere: it's how they sign in.",
    );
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
    // The email didn't change, so it isn't sent (a new one would sign them out everywhere).
    expect(bodies[0]).toEqual({ full_name: "Victor Viewer", role: "viewer", phone: null });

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
      phone: null,
    });
  });
});

describe("Deactivate and reactivate", () => {
  const LAST_OWNER = "Every organisation needs an owner. Make someone else an owner first.";

  it("shows the last-Owner refusal (409) as a form error, not on the email field", async () => {
    mockUsers();
    server.use(http.put("/api/users/:id", () => HttpResponse.json({ detail: LAST_OWNER }, { status: 409 })));
    const { user } = await renderUsers();
    await user.click(screen.getByRole("button", { name: "Actions for Vic Viewer" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Vic Viewer" });
    const name = within(dialog).getByLabelText("Full name");
    await user.clear(name);
    await user.type(name, "Victor Viewer");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(await within(dialog).findByText(LAST_OWNER)).toBeInTheDocument();
    expect(within(dialog).queryByText("A user with this email address already exists.")).not.toBeInTheDocument();
    expect(within(dialog).getByLabelText("Work email")).toHaveAttribute("aria-invalid", "false");
  });

  it("shows the server's message when deactivating the only Owner is refused (409)", async () => {
    mockUsers();
    server.use(http.delete("/api/users/:id", () => HttpResponse.json({ detail: LAST_OWNER }, { status: 409 })));
    const { user } = await renderUsers();
    await user.click(screen.getByRole("button", { name: "Actions for Vic Viewer" }));
    await user.click(await screen.findByRole("menuitem", { name: "Deactivate" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Deactivate Vic Viewer?" });
    await user.click(within(confirm).getByRole("button", { name: "Deactivate" }));

    expect(await screen.findByText(LAST_OWNER)).toBeInTheDocument();
    expect(screen.queryByText("Vic Viewer deactivated")).not.toBeInTheDocument();
  });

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

async function openEditDialog(user: ReturnType<typeof renderPage>["user"], name: string) {
  await user.click(screen.getByRole("button", { name: `Actions for ${name}` }));
  await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
  return screen.findByRole("dialog", { name: `Edit ${name}` });
}

describe("UserDialog email and phone", () => {
  it("lets an admin change someone's email, and sends it only when it changed", async () => {
    mockUsers();
    const bodies: unknown[] = [];
    server.use(
      http.put("/api/users/:id", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(makeUser({ email: "victor@example.com" }));
      }),
    );
    const { user } = await renderUsers();
    const dialog = await openEditDialog(user, "Vic Viewer");
    expect(within(dialog).getByText("Update their name, email, phone, role or password.")).toBeInTheDocument();

    const email = within(dialog).getByLabelText("Work email");
    expect(email).toHaveValue("vic@example.com");
    await user.clear(email);
    await user.type(email, "victor@example.com");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("Changes saved")).toBeInTheDocument();
    expect(bodies).toEqual([{ full_name: "Vic Viewer", role: "viewer", phone: null, email: "victor@example.com" }]);
  });

  it("treats a change of case as no change to the email", async () => {
    mockUsers();
    const bodies: unknown[] = [];
    server.use(
      http.put("/api/users/:id", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(makeUser());
      }),
    );
    const { user } = await renderUsers();
    const dialog = await openEditDialog(user, "Vic Viewer");
    const email = within(dialog).getByLabelText("Work email");
    await user.clear(email);
    await user.type(email, "Vic@Example.com");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("Changes saved")).toBeInTheDocument();
    expect(bodies).toEqual([{ full_name: "Vic Viewer", role: "viewer", phone: null }]);
  });

  it("shows an email someone else already uses (409) on the email field when editing", async () => {
    mockUsers();
    server.use(
      http.put("/api/users/:id", () => HttpResponse.json({ detail: "A user with this email already exists" }, { status: 409 })),
    );
    const { user } = await renderUsers();
    const dialog = await openEditDialog(user, "Vic Viewer");
    const email = within(dialog).getByLabelText("Work email");
    await user.clear(email);
    await user.type(email, "ivy@example.com");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));

    expect(await within(dialog).findByText("A user with this email address already exists.")).toBeInTheDocument();
    expect(email).toHaveAttribute("aria-invalid", "true");
    expect(email).toHaveFocus();
    // On the field, not in a banner.
    expect(within(dialog).queryByText("A user with this email already exists")).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Edit Vic Viewer" })).toBeInTheDocument();
  });

  it("adds a user with their phone in international form", async () => {
    mockUsers();
    let body: unknown;
    server.use(
      http.post("/api/users", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeUser({ id: 9 }), { status: 201 });
      }),
    );
    const { user } = await renderUsers();
    const dialog = await openAddDialog(user);

    await user.type(within(dialog).getByLabelText("Full name"), "New Person");
    await user.type(within(dialog).getByLabelText("Work email"), "new@example.com");
    const phone = within(dialog).getByLabelText(/^Phone/);
    expect(phone).toHaveAccessibleDescription("Include the country code, for example +971 50 123 4567.");
    await user.type(phone, "00971 50 123 4567");
    await user.type(within(dialog).getByLabelText("Password"), STRONG_PASSWORD);
    await user.click(within(dialog).getByRole("button", { name: "Add user" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(body).toEqual({
      email: "new@example.com",
      password: STRONG_PASSWORD,
      full_name: "New Person",
      role: "viewer",
      phone: "+971501234567",
    });
  });

  it("refuses a phone number without a country code, without saving", async () => {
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
    const phone = within(dialog).getByLabelText(/^Phone/);
    await user.type(phone, "050 123 4567");
    await user.type(within(dialog).getByLabelText("Password"), STRONG_PASSWORD);
    await user.click(within(dialog).getByRole("button", { name: "Add user" }));

    expect(
      await within(dialog).findByText("Enter the number with its country code, like +971 50 123 4567."),
    ).toBeInTheDocument();
    expect(phone).toHaveAttribute("aria-invalid", "true");
    expect(phone).toHaveFocus();
    expect(posted).toBe(false);
  });

  it("shows their saved phone, clears it with null, and maps the API's phone error to the field", async () => {
    mockUsers([...people.slice(0, 1), makeUser({ id: 2, full_name: "Vic Viewer", phone: "+971501234567" })]);
    const bodies: unknown[] = [];
    server.use(
      http.put("/api/users/:id", async ({ request }) => {
        bodies.push(await request.json());
        return bodies.length === 1
          ? HttpResponse.json({ detail: [{ loc: ["body", "phone"], msg: "Value error, Not a phone number" }] }, { status: 422 })
          : HttpResponse.json(makeUser());
      }),
    );
    const { user } = await renderUsers();
    const dialog = await openEditDialog(user, "Vic Viewer");
    const phone = within(dialog).getByLabelText(/^Phone/);
    expect(phone).toHaveValue("+971501234567");

    await user.clear(phone);
    await user.type(phone, "+971 50 765 4321");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await within(dialog).findByText("Not a phone number")).toBeInTheDocument();
    expect(phone).toHaveFocus();
    expect(bodies[0]).toEqual({ full_name: "Vic Viewer", role: "viewer", phone: "+971507654321" });

    await user.clear(phone);
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Changes saved")).toBeInTheDocument();
    expect(bodies[1]).toEqual({ full_name: "Vic Viewer", role: "viewer", phone: null });
  });
});

describe("Resetting someone's two-step sign-in", () => {
  it("says Off with nothing to reset when it isn't on, and isn't offered when adding", async () => {
    mockUsers();
    const { user } = await renderUsers();
    let dialog = await openEditDialog(user, "Vic Viewer");
    expect(within(dialog).getByText("Two-step sign-in: Off")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Reset" })).not.toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    dialog = await openAddDialog(user);
    expect(within(dialog).queryByText(/Two-step sign-in:/)).not.toBeInTheDocument();
  });

  it("asks first: Cancel sends nothing, Reset posts the reset and the row says Off", async () => {
    let list: User[] = [people[0]!, makeUser({ id: 2, full_name: "Vic Viewer", two_step_enabled: true })];
    server.use(http.get("/api/users", () => HttpResponse.json(list)));
    const resets: string[] = [];
    server.use(
      http.post("/api/users/:id/two-step/reset", ({ params }) => {
        resets.push(String(params.id));
        list = list.map((u) => (u.id === 2 ? { ...u, two_step_enabled: false } : u));
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = await renderUsers();
    const dialog = await openEditDialog(user, "Vic Viewer");
    expect(within(dialog).getByText("Two-step sign-in: On")).toBeInTheDocument();
    const reset = within(dialog).getByRole("button", { name: "Reset" });
    expect(reset).toHaveAccessibleDescription("Two-step sign-in: On");

    await user.click(reset);
    let confirm = await screen.findByRole("alertdialog", { name: "Reset two-step sign-in for Vic Viewer?" });
    expect(
      within(confirm).getByText(
        "Use this if they lost their phone and recovery codes. They'll be signed out everywhere, and set it up again at their next sign-in if it's required.",
      ),
    ).toBeInTheDocument();
    await user.click(within(confirm).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(resets).toEqual([]);
    await waitFor(() => expect(reset).toHaveFocus());

    await user.click(reset);
    confirm = await screen.findByRole("alertdialog", { name: "Reset two-step sign-in for Vic Viewer?" });
    await user.click(within(confirm).getByRole("button", { name: "Reset" }));

    expect(await screen.findByText("Two-step sign-in reset for Vic Viewer.")).toBeInTheDocument();
    expect(resets).toEqual(["2"]);
    // The dialog stays open, now saying Off, and the list behind it refreshes.
    const status = within(dialog).getByText("Two-step sign-in: Off");
    expect(within(dialog).queryByRole("button", { name: "Reset" })).not.toBeInTheDocument();
    await waitFor(() => expect(status).toHaveFocus());
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(within(rowFor("Vic Viewer")).getAllByRole("cell")[3]).toHaveTextContent(/^Off$/));
  });

  it("shows a refused reset in the dialog", async () => {
    mockUsers([people[0]!, makeUser({ id: 2, full_name: "Vic Viewer", two_step_enabled: true })]);
    server.use(
      http.post("/api/users/:id/two-step/reset", () =>
        HttpResponse.json({ detail: "Not found. It may have been removed." }, { status: 404 }),
      ),
    );
    const { user } = await renderUsers();
    const dialog = await openEditDialog(user, "Vic Viewer");
    await user.click(within(dialog).getByRole("button", { name: "Reset" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Reset two-step sign-in for Vic Viewer?" });
    await user.click(within(confirm).getByRole("button", { name: "Reset" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Not found. It may have been removed.");
    expect(within(dialog).getByText("Two-step sign-in: On")).toBeInTheDocument();
  });
});

describe("Invites", () => {
  it("dialog defaults to Invite by email when options.invites", async () => {
    mockUsers();
    mockOptions(true);
    let body: unknown;
    server.use(
      http.post("/api/users", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeUser({ id: 9, full_name: "New Person", invite_status: "pending" }), { status: 201 });
      }),
    );
    const { user } = await renderUsers();
    const dialog = await openAddDialog(user);

    const invite = await within(dialog).findByRole("radio", { name: /^Invite by email/ });
    expect(invite).toBeChecked();
    expect(within(dialog).getByRole("radio", { name: /^Set a password/ })).not.toBeChecked();
    expect(within(dialog).queryByLabelText("Password")).not.toBeInTheDocument();

    await user.type(within(dialog).getByLabelText("Full name"), "New Person");
    await user.type(within(dialog).getByLabelText("Work email"), "new@example.com");
    await user.click(within(dialog).getByRole("button", { name: "Send invite" }));

    expect(await screen.findByText("Invite on its way to new@example.com.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(body).toEqual({ email: "new@example.com", full_name: "New Person", role: "viewer", phone: null, invite: true });
  });

  it("can still set a password when invites are available", async () => {
    mockUsers();
    mockOptions(true);
    let body: unknown;
    server.use(
      http.post("/api/users", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeUser({ id: 9 }), { status: 201 });
      }),
    );
    const { user } = await renderUsers();
    const dialog = await openAddDialog(user);

    await user.click(await within(dialog).findByRole("radio", { name: /^Set a password/ }));
    await user.type(within(dialog).getByLabelText("Full name"), "New Person");
    await user.type(within(dialog).getByLabelText("Work email"), "new@example.com");
    await user.type(within(dialog).getByLabelText("Password"), STRONG_PASSWORD);
    await user.click(within(dialog).getByRole("button", { name: "Add user" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(body).toEqual({
      email: "new@example.com",
      password: STRONG_PASSWORD,
      full_name: "New Person",
      role: "viewer",
      phone: null,
    });
  });

  it("only Set a password when invites unavailable", async () => {
    mockUsers();
    const { user } = await renderUsers();
    const dialog = await openAddDialog(user);

    expect(within(dialog).getByLabelText("Password")).toBeInTheDocument();
    expect(within(dialog).queryByRole("radio")).not.toBeInTheDocument();
    expect(within(dialog).queryByText(/Invite by email/)).not.toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Add user" })).toBeInTheDocument();
  });

  it("says so when invites stop working, and offers only a password", async () => {
    mockUsers();
    mockOptions(true);
    const unavailable =
      "Email invites aren't available: set up the email server and the public address, or set a password instead.";
    server.use(http.post("/api/users", () => HttpResponse.json({ detail: unavailable }, { status: 503 })));
    const { user } = await renderUsers();
    const dialog = await openAddDialog(user);

    await within(dialog).findByRole("radio", { name: /^Invite by email/ });
    mockOptions(false); // what /auth/options now says
    await user.type(within(dialog).getByLabelText("Full name"), "New Person");
    await user.type(within(dialog).getByLabelText("Work email"), "new@example.com");
    await user.click(within(dialog).getByRole("button", { name: "Send invite" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(unavailable);
    expect(await within(dialog).findByLabelText("Password")).toBeInTheDocument();
    expect(within(dialog).queryByRole("radio")).not.toBeInTheDocument();
  });

  it("pending user shows Invited · Resend", async () => {
    mockUsers([people[0]!, makeUser({ id: 2, full_name: "Vic Viewer", invite_status: "pending", last_login_at: null })]);
    await renderUsers();

    const status = within(rowFor("Vic Viewer")).getAllByRole("cell")[2]!;
    expect(status).toHaveTextContent(/^Invited · Resend$/);
    expect(within(status).getByRole("button", { name: "Resend invite to Vic Viewer" })).toBeInTheDocument();
    expect(within(rowFor("Ada Admin")).getAllByRole("cell")[2]).toHaveTextContent(/^Active$/);
  });

  it("failed invite shows Invite not sent · Resend", async () => {
    mockUsers([people[0]!, makeUser({ id: 2, full_name: "Vic Viewer", invite_status: "failed", last_login_at: null })]);
    await renderUsers();

    const status = within(rowFor("Vic Viewer")).getAllByRole("cell")[2]!;
    expect(status).toHaveTextContent(/^Invite not sent · Resend$/);
    expect(within(status).getByRole("button", { name: "Resend invite to Vic Viewer" })).toBeInTheDocument();
  });

  it("shows a deactivated invitee as inactive, with nothing to resend", async () => {
    mockUsers([
      people[0]!,
      makeUser({ id: 2, full_name: "Vic Viewer", invite_status: "pending", is_active: false, last_login_at: null }),
    ]);
    await renderUsers();

    const status = within(rowFor("Vic Viewer")).getAllByRole("cell")[2]!;
    expect(status).toHaveTextContent(/^Inactive$/);
    expect(within(status).queryByRole("button")).not.toBeInTheDocument();
  });

  it("resend calls the API and announces it", async () => {
    let list: User[] = [
      people[0]!,
      makeUser({ id: 2, full_name: "Vic Viewer", invite_status: "failed", last_login_at: null }),
    ];
    mockUsers();
    server.use(http.get("/api/users", () => HttpResponse.json(list)));
    const resent: string[] = [];
    server.use(
      http.post("/api/users/:id/invite", ({ params }) => {
        resent.push(String(params.id));
        list = list.map((u) => (u.id === 2 ? { ...u, invite_status: "pending" } : u));
        return HttpResponse.json(list[1], { status: 202 });
      }),
    );
    const { user } = await renderUsers();

    const resend = within(rowFor("Vic Viewer")).getByRole("button", { name: "Resend invite to Vic Viewer" });
    await user.click(resend);

    expect(await screen.findByText("Invite sent again to vic@example.com.")).toBeInTheDocument();
    expect(resent).toEqual(["2"]);
    await waitFor(() => expect(within(rowFor("Vic Viewer")).getAllByRole("cell")[2]).toHaveTextContent(/^Invited · Resend$/));
    expect(within(rowFor("Vic Viewer")).getByRole("button", { name: "Resend invite to Vic Viewer" })).toHaveFocus();
  });

  it("explains a resend that has to wait", async () => {
    mockUsers([people[0]!, makeUser({ id: 2, full_name: "Vic Viewer", invite_status: "pending", last_login_at: null })]);
    server.use(
      http.post("/api/users/:id/invite", () =>
        HttpResponse.json({ detail: "Wait a minute before sending another invite." }, { status: 429 }),
      ),
    );
    const { user } = await renderUsers();

    await user.click(within(rowFor("Vic Viewer")).getByRole("button", { name: "Resend invite to Vic Viewer" }));
    expect(await screen.findByText("Wait a minute before sending another invite.")).toBeInTheDocument();
  });

  it("warns that setting a password cancels a pending invite", async () => {
    mockUsers([people[0]!, makeUser({ id: 2, full_name: "Vic Viewer", invite_status: "pending", last_login_at: null })]);
    const { user } = await renderUsers();
    const dialog = await openEditDialog(user, "Vic Viewer");

    expect(within(dialog).getByLabelText("New password")).toHaveAccessibleDescription(
      /Leave blank to keep their invite\. Setting a password cancels it\./,
    );
  });
});
