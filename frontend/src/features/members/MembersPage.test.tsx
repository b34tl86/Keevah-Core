import { setWidth, resetWidth } from "@/test/width";
import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { LegacyRedirect } from "@/components/layout/LegacyRedirect";
import { withCaps } from "@/test/caps";
import { server, testFile } from "@/test/msw";
import { makeMe, makeTenant, renderRoutes } from "@/test/render";
import { builtinRoles, makeMember, mockRoles, ROLE_IDS } from "@/test/roles";
import type { Me, Member, MemberInvite, MemberUpdate } from "@/types/api";
import { MembersPage } from "./MembersPage";

const member = (overrides: Partial<Member>): Member =>
  makeMember({ departments: ["sales", "support"], last_login_at: "2026-10-22T08:30:00", ...overrides });

const ana = member({});
const owner = member({
  user_id: 2,
  email: "owner@harbourline.test",
  full_name: "Owner Person",
  role: "owner",
  role_id: ROLE_IDS.owner,
  role_name: "Owner",
  full_access: true,
  departments: null,
  can_export: true,
  can_manage: false,
  can_edit_account: false,
});
const invited = member({ user_id: 6, email: "ben@harbourline.test", full_name: "Ben Okafor", invite_status: "pending", departments: null, last_login_at: null });
const failed = member({ user_id: 7, email: "cara@harbourline.test", full_name: "Cara Lim", invite_status: "failed", departments: null, last_login_at: null });
const off = member({ user_id: 8, email: "dev@harbourline.test", full_name: "Dev Shah", is_active: false, departments: null });

const routes: RouteObject[] = [
  { path: "/settings/members", element: <MembersPage /> },
  { path: "/audit/people/:id", element: <p>Activity page</p> },
  { path: "/settings/users", element: <LegacyRedirect to="/settings/members" /> },
];

function mockApi(list: Member[] = [owner, ana, invited, failed, off], roles = builtinRoles(["owner", "admin", "manager", "receptionist", "staff"])) {
  const puts: MemberUpdate[] = [];
  const posts: MemberInvite[] = [];
  const asked: string[] = [];
  mockRoles(roles);
  server.use(
    http.post("/api/tenants/:id/members", async ({ request }) => {
      const body = (await request.json()) as MemberInvite;
      posts.push(body);
      return HttpResponse.json(makeMember({ email: body.email, full_name: body.full_name }), { status: 201 });
    }),
    http.get("/api/tenants/:id/members", ({ params }) => {
      asked.push(String(params.id));
      return HttpResponse.json(list.map((m) => ({ ...m, tenant_id: Number(params.id) })));
    }),
    http.put("/api/tenants/:id/members/:userId", async ({ request, params }) => {
      const body = (await request.json()) as MemberUpdate;
      puts.push(body);
      const found = list.find((m) => m.user_id === Number(params.userId))!;
      return HttpResponse.json({ ...found, ...body });
    }),
    http.get("/api/tenants/:id", () => HttpResponse.json(makeTenant())),
    http.get("/api/tenants", () => HttpResponse.json([makeTenant()])),
    http.get("/auth/options", () => HttpResponse.json({ password_reset: true, invites: true, first_run: false })),
  );
  return { puts, posts, asked };
}

const render = (me: Me = makeMe("owner"), path = "/settings/members") => renderRoutes(routes, { path, me });

describe("MembersPage", () => {
  it("lists members with role, access, status and last sign-in", async () => {
    mockApi();
    render();
    const row = within(await screen.findByRole("row", { name: /Ana Kaya/ }));
    expect(row.getByText("Staff")).toBeInTheDocument();
    expect(row.getAllByText("Transcripts · Sales, Support").length).toBeGreaterThan(0);
    expect(row.getByText("Active")).toBeInTheDocument();
    for (const s of ["Invited", "Invite failed", "Switched off"]) expect(screen.getByText(s)).toBeInTheDocument();
    expect(within(screen.getByRole("row", { name: /Owner Person/ })).getAllByText("Full access").length).toBeGreaterThan(0);
  });

  it("shows row actions only when can_manage", async () => {
    mockApi();
    render();
    expect(within(await screen.findByRole("row", { name: /Owner Person/ })).queryByRole("button", { name: /Edit/ })).toBeNull();
    expect(within(screen.getByRole("row", { name: /Ana Kaya/ })).getByRole("button", { name: "Edit Ana Kaya" })).toBeInTheDocument();
  });

  it("shows the switches for Manager and Staff only", async () => {
    mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Invite someone" }));
    expect(await screen.findByLabelText("Can export call logs")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Role"), "Admin");
    expect(screen.queryByLabelText("Can export call logs")).toBeNull();
    await user.selectOptions(screen.getByLabelText("Role"), "Manager");
    // A Manager starts with export on, Staff with it off.
    expect(screen.getByLabelText("Can export call logs")).toBeChecked();
  });

  it("offers only the roles the API says they may give", async () => {
    mockApi(undefined, builtinRoles());
    const { user } = render(makeMe("admin"));
    await user.click(await screen.findByRole("button", { name: "Invite someone" }));
    const options = within(await screen.findByLabelText("Role"))
      .getAllByRole("option")
      .map((o) => o.textContent);
    expect(options).toEqual(["Admin", "Manager", "Receptionist", "Staff"]);
  });

  it("refuses an empty department choice", async () => {
    const { puts } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Edit Ana Kaya" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByLabelText("Support"));
    await user.click(within(dialog).getByLabelText("No longer a department: Sales"));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Choose at least one department, or All departments")).toBeInTheDocument();
    expect(puts).toEqual([]);
  });

  it("flags a department the organisation no longer has, and still saves the other switches", async () => {
    const { puts } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Edit Ana Kaya" }));
    expect(await screen.findByText("No longer a department: Sales")).toBeInTheDocument();
    await user.click(screen.getByLabelText("Can export call logs"));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(puts).toEqual([{ can_export: true }]));
  });

  it("shows account fields only when can_edit_account, and explains a shared account", async () => {
    mockApi([member({ shared_account: true, can_edit_account: false })]);
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Edit Ana Kaya" }));
    await screen.findByRole("dialog");
    expect(screen.queryByLabelText("Email")).toBeNull();
    expect(screen.getByText(/only they can change their sign-in details/)).toBeInTheDocument();
  });

  it("switches someone off after asking", async () => {
    const { puts } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "More actions for Ana Kaya" }));
    await user.click(await screen.findByRole("menuitem", { name: "Switch off" }));
    await user.click(await screen.findByRole("button", { name: "Switch off" }));
    await waitFor(() => expect(puts).toEqual([{ is_active: false }]));
  });

  it("redirects /settings/users to /settings/members", async () => {
    mockApi();
    const { router } = render(makeMe("owner"), "/settings/users");
    await waitFor(() => expect(router.state.location.pathname).toBe("/settings/members"));
  });

  it("lets an operator manage an organisation's members from the picker", async () => {
    const { asked } = mockApi();
    render(makeMe("super_admin"), "/settings/members?tenant_id=7");
    await waitFor(() => expect(asked).toContain("7"));
    expect(await screen.findByRole("button", { name: "Invite someone" })).toBeInTheDocument();
  });

  it("invites with the chosen role's id and extension", async () => {
    const { posts } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Invite someone" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Full name"), "Rae Desk");
    await user.type(within(dialog).getByLabelText("Email"), "rae@harbourline.test");
    await user.selectOptions(within(dialog).getByLabelText("Role"), "Receptionist");
    await user.type(within(dialog).getByLabelText(/Extension/), "204");
    await user.click(within(dialog).getByRole("button", { name: "Send invite" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toMatchObject({ role_id: ROLE_IDS.receptionist, extension: "204", can_export: false });
  });

  it("shows what the chosen role can and can't do", async () => {
    mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Edit Ana Kaya" }));
    const dialog = await screen.findByRole("dialog");
    const what = within(await within(dialog).findByRole("region", { name: "What they can do" }));
    expect(what.getByText("Live calls").nextElementSibling).toHaveTextContent("No access");
    await user.selectOptions(within(dialog).getByLabelText("Role"), "Receptionist");
    expect(what.getByText("Live calls").nextElementSibling).toHaveTextContent("Take a call to their own phone, Send a call to the fallback");
    expect(what.getByText("People").nextElementSibling).toHaveTextContent("No access");
  });

  it("changes someone's role and extension, and refuses one that isn't digits", async () => {
    const { puts } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Edit Ana Kaya" }));
    const dialog = await screen.findByRole("dialog");
    await user.selectOptions(within(dialog).getByLabelText("Role"), "Receptionist");
    await user.type(within(dialog).getByLabelText(/Extension/), "20#");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Use digits only, like 204.")).toBeInTheDocument();
    expect(puts).toEqual([]);
    await user.clear(within(dialog).getByLabelText(/Extension/));
    await user.type(within(dialog).getByLabelText(/Extension/), "204");
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(puts).toEqual([{ role_id: ROLE_IDS.receptionist, extension: "204" }]));
  });

  it("suggests an extension from the Staff directory by name", async () => {
    mockApi();
    server.use(
      http.get("/api/tenants/:id", () =>
        HttpResponse.json(makeTenant({ staff_directory: [{ name: "Ana Kaya", extension: "231", department: null }] })),
      ),
    );
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Edit Ana Kaya" }));
    await user.click(await screen.findByRole("button", { name: "Use 231 from the Staff directory" }));
    expect(screen.getByLabelText(/Extension/)).toHaveValue("231");
  });

  it("shows a custom role by its name", async () => {
    mockApi([member({ role: "custom", role_id: 20, role_name: "Front desk" })]);
    render();
    const row = within(await screen.findByRole("row", { name: /Ana Kaya/ }));
    expect(row.getByText("Front desk")).toBeInTheDocument();
  });
});

describe("MembersPage: extra access", () => {
  const openEdit = async (me: Me = makeMe("owner"), list?: Member[]) => {
    const api = mockApi(list);
    const utils = render(me);
    await utils.user.click(await screen.findByRole("button", { name: "Edit Ana Kaya" }));
    const dialog = await screen.findByRole("dialog");
    return { ...api, ...utils, dialog };
  };

  it("shows the fieldset for a Staff member and hides it for an Admin", async () => {
    const { user, dialog } = await openEdit();
    expect(within(dialog).getByText("Extra access")).toBeInTheDocument();
    for (const name of ["View contacts", "Add and edit contacts", "Merge and delete contacts", "View appointments", "Manage branding",
      "Manage staff directory", "Manage who calls can be emailed to"]) {
      expect(within(dialog).getByRole("checkbox", { name })).not.toBeChecked();
    }
    await user.selectOptions(within(dialog).getByLabelText("Role"), "Admin");
    expect(within(dialog).queryByText("Extra access")).not.toBeInTheDocument();
  });

  it("lists only what the person making the change holds", async () => {
    const admin = withCaps(makeMe("admin"), { remove: ["appointments.view", "appointments.manage", "contacts.delete"] });
    const { dialog } = await openEdit(admin);
    const boxes = within(dialog)
      .getAllByRole("checkbox")
      .map((b) => b.id)
      .filter((id) => id.includes("-extra-"));
    expect(boxes.map((id) => id.split("-extra-")[1])).toEqual([
      "contacts.view", "contacts.edit", "branding.manage", "settings.staff", "settings.sharing", "guide.view", "guide.ask", "calls.meetings", "calls.meetings_outside",
      "calls.resend_email",
    ]);
  });

  it("ticks View when Add and edit is ticked, and keeps it while it's needed", async () => {
    const { user, dialog } = await openEdit();
    await user.click(within(dialog).getByRole("checkbox", { name: "Add and edit contacts" }));
    const view = within(dialog).getByRole("checkbox", { name: "View contacts" });
    expect(view).toBeChecked();
    expect(view).toBeDisabled();
    await user.click(within(dialog).getByRole("checkbox", { name: "Add and edit contacts" }));
    expect(view).toBeEnabled();
  });

  it("ticks View appointments when Manage appointments is ticked, and keeps it while it's needed", async () => {
    const { user, dialog } = await openEdit();
    await user.click(within(dialog).getByRole("checkbox", { name: "Manage appointments" }));
    const view = within(dialog).getByRole("checkbox", { name: "View appointments" });
    expect(view).toBeChecked();
    expect(view).toBeDisabled();
    await user.click(within(dialog).getByRole("checkbox", { name: "Manage appointments" }));
    expect(view).toBeEnabled();
  });

  it("ticks Start meetings when Add outside numbers to meetings is ticked, and keeps it while it's needed", async () => {
    const { user, dialog } = await openEdit();
    await user.click(within(dialog).getByRole("checkbox", { name: "Add outside numbers to meetings" }));
    const start = within(dialog).getByRole("checkbox", { name: "Start meetings" });
    expect(start).toBeChecked();
    await user.click(within(dialog).getByRole("checkbox", { name: "Add outside numbers to meetings" }));
    expect(start).toBeChecked();
  });

  it("sends extra_caps only when it changed", async () => {
    const { user, puts, dialog } = await openEdit();
    await user.click(within(dialog).getByLabelText("Can export call logs"));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(puts).toEqual([{ can_export: true }]));
  });

  it("sends the new list, with View included", async () => {
    const { user, puts, dialog } = await openEdit();
    await user.click(within(dialog).getByRole("checkbox", { name: "Add and edit contacts" }));
    await user.click(within(dialog).getByRole("checkbox", { name: "View appointments" }));
    await user.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(puts).toEqual([{ extra_caps: ["appointments.view", "contacts.edit", "contacts.view"] }]));
  });

  it("includes it in What they can do", async () => {
    const { user, dialog } = await openEdit();
    const what = within(await within(dialog).findByRole("region", { name: "What they can do" }));
    expect(what.getByText("Contacts").nextElementSibling).toHaveTextContent("No access");
    await user.click(within(dialog).getByRole("checkbox", { name: "Add and edit contacts" }));
    expect(what.getByText("Contacts").nextElementSibling).toHaveTextContent("View contacts, Add and edit contacts");
  });

  it("shows extra access in the list", async () => {
    mockApi([member({ extra_caps: ["contacts.edit", "contacts.view"] })]);
    render();
    const row = within(await screen.findByRole("row", { name: /Ana Kaya/ }));
    expect(row.getAllByText(/Contacts: edit/).length).toBeGreaterThan(0);
  });

  it("sends extra access with an invite", async () => {
    const { posts } = mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Invite someone" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Full name"), "Rae Desk");
    await user.type(within(dialog).getByLabelText("Email"), "rae@harbourline.test");
    await user.click(within(dialog).getByRole("checkbox", { name: "View contacts" }));
    await user.click(within(dialog).getByRole("button", { name: "Send invite" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toMatchObject({ extra_caps: ["contacts.view"] });
  });

  it("doesn't offer extra access to someone who may invite but not change access", async () => {
    mockApi();
    const { user } = render(withCaps(makeMe("admin"), { remove: ["members.change_role"] }));
    await user.click(await screen.findByRole("button", { name: "Invite someone" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Departments")).toBeInTheDocument();
    expect(within(dialog).queryByText("Extra access")).not.toBeInTheDocument();
  });
});

describe("MembersPage: find, filter and sort", () => {
  const front = member({ user_id: 9, email: "zed@harbourline.test", full_name: "Zed Mora", role: "custom", role_id: 20, role_name: "Front desk" });
  const names = () =>
    screen
      .getAllByRole("row")
      .slice(1)
      .map((r) => within(r).getAllByRole("cell")[0]!.textContent ?? "");
  const has = (name: string) => screen.queryByRole("row", { name: new RegExp(name) });

  beforeEach(() => window.sessionStorage.clear());

  it("finds members by role name as you type", async () => {
    mockApi([owner, ana, front]);
    const { user } = render();
    await screen.findByRole("row", { name: /Ana Kaya/ });
    await user.type(screen.getByRole("searchbox", { name: "Find a member" }), "front desk");
    expect(has("Zed Mora")).toBeInTheDocument();
    expect(has("Ana Kaya")).toBeNull();
    expect(has("Owner Person")).toBeNull();
    expect(screen.getByText("Showing 1 of 3")).toBeInTheDocument();
  });

  it("finds members by extension and by department", async () => {
    const dialled = member({ user_id: 11, email: "kim@harbourline.test", full_name: "Kim Ode", extension: "1023", departments: ["sales_team"] });
    mockApi([owner, ana, dialled]);
    const { user } = render();
    await screen.findByRole("row", { name: /Ana Kaya/ });
    const box = screen.getByRole("searchbox", { name: "Find a member" });
    await user.type(box, "1023");
    expect(has("Kim Ode")).toBeInTheDocument();
    expect(has("Ana Kaya")).toBeNull();
    await user.clear(box);
    await user.type(box, "sales team");
    expect(has("Kim Ode")).toBeInTheDocument();
    expect(has("Owner Person")).toBeNull();
  });

  it("shows only invited people under the Invited status filter", async () => {
    mockApi();
    const { user } = render();
    await screen.findByRole("row", { name: /Ana Kaya/ });
    await user.click(screen.getByRole("button", { name: "Filter" }));
    await user.click(await screen.findByRole("checkbox", { name: "Invited" }));
    expect(has("Ben Okafor")).toBeInTheDocument();
    for (const gone of ["Ana Kaya", "Owner Person", "Dev Shah"]) expect(has(gone)).toBeNull();
    expect(screen.getByText("Showing 2 of 5")).toBeInTheDocument();
  });

  it("counts a failed invite as Invited, and neither as Active", async () => {
    mockApi();
    const { user } = render();
    await screen.findByRole("row", { name: /Ana Kaya/ });
    await user.click(screen.getByRole("button", { name: "Filter" }));
    await user.click(await screen.findByRole("checkbox", { name: "Invited" }));
    expect(has("Ben Okafor")).toBeInTheDocument();
    expect(has("Cara Lim")).toBeInTheDocument();
    expect(screen.getByText("Showing 2 of 5")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Invited" }));
    await user.click(screen.getByRole("checkbox", { name: "Active" }));
    expect(has("Ben Okafor")).toBeNull();
    expect(has("Cara Lim")).toBeNull();
    expect(has("Ana Kaya")).toBeInTheDocument();
  });

  it("sorts by email and reverses on the second click", async () => {
    mockApi();
    const { user } = render();
    await screen.findByRole("row", { name: /Ana Kaya/ });
    const header = screen.getByRole("columnheader", { name: /Email/ });
    await user.click(within(header).getByRole("button", { name: /Email/ }));
    expect(header).toHaveAttribute("aria-sort", "ascending");
    const asc = names();
    expect(asc.map((n) => n.slice(0, 3))).toEqual(["Ana", "Ben", "Car", "Dev", "Own"]);
    await user.click(within(header).getByRole("button", { name: /Email/ }));
    expect(header).toHaveAttribute("aria-sort", "descending");
    expect(names()).toEqual([...asc].reverse());
    expect(screen.getByText("Sorted by Email, Z to A")).toBeInTheDocument();
  });

  it("keeps the find box and filters after switching someone off", async () => {
    const { puts } = mockApi();
    const { user } = render();
    await screen.findByRole("row", { name: /Ana Kaya/ });
    const box = screen.getByRole("searchbox", { name: "Find a member" });
    await user.type(box, "Ana");
    await user.click(screen.getByRole("button", { name: "More actions for Ana Kaya" }));
    await user.click(await screen.findByRole("menuitem", { name: "Switch off" }));
    await user.click(await screen.findByRole("button", { name: "Switch off" }));
    await waitFor(() => expect(puts).toEqual([{ is_active: false }]));
    await screen.findByRole("row", { name: /Ana Kaya/ });
    expect(screen.getByRole("searchbox", { name: "Find a member" })).toHaveValue("Ana");
    expect(has("Ben Okafor")).toBeNull();
    expect(screen.getByText("Showing 1 of 5")).toBeInTheDocument();
  });
});

describe("MembersPage: uploading members (#51)", () => {
  it("shows an Owner Upload list beside Invite someone", async () => {
    mockApi();
    render();
    await screen.findByRole("row", { name: /Ana Kaya/ });
    expect(screen.getByRole("button", { name: "Invite someone" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload list" })).toBeEnabled();
  });

  it("keeps Upload from a Manager who can't invite, who can still download the shown rows", async () => {
    mockApi();
    const { user } = render(makeMe("manager"));
    await screen.findByRole("row", { name: /Ana Kaya/ });
    expect(screen.queryByRole("button", { name: "Upload list" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Download" }));
    expect(await screen.findByRole("menuitem", { name: "Shown rows (CSV)" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Template (CSV)" })).not.toBeInTheDocument();
  });

  it("refreshes the list after Apply", async () => {
    const { asked } = mockApi();
    server.use(
      http.post("/api/tenants/:id/imports/members/preview", () =>
        HttpResponse.json({
          rows: [{ line: 2, status: "new", reason: null, values: { Name: "New Person", Email: "n@x.test" } }],
          counts: { new: 1, update: 0, same: 0, error: 0 },
          over_limit: 0,
        }),
      ),
      http.post("/api/tenants/:id/imports/members/apply", () => HttpResponse.json({ added: 1, updated: 0, skipped: 0, errors: [] })),
    );
    const { user } = render();
    await screen.findByRole("row", { name: /Ana Kaya/ });
    const before = asked.length;
    await user.click(screen.getByRole("button", { name: "Upload list" }));
    await user.upload(await screen.findByLabelText(/choose a file/i), testFile(["Name,Email\nNew Person,n@x.test\n"], "m.csv", "text/csv"));
    await user.click(await screen.findByRole("button", { name: "Apply" }));
    await waitFor(() => expect(asked.length).toBeGreaterThan(before));
  });
});

describe("MembersPage: on phones (#56)", () => {
  beforeEach(() => setWidth(375));
  afterEach(() => resetWidth());

  it("lists members as rows, not a table", async () => {
    mockApi();
    render();
    const row = within((await screen.findByText("Ana Kaya")).closest("li")!);
    expect(screen.queryByRole("table")).toBeNull();
    expect(row.getByText("ana.kaya@harbourline.test")).toBeInTheDocument();
    expect(row.getByText("Staff")).toBeInTheDocument();
    expect(row.getByText("Active")).toBeInTheDocument();
    expect(row.getByText("Transcripts · Sales, Support")).toBeInTheDocument();
  });

  it("an owner's menu for an active member lists Edit, Switch off and Remove", async () => {
    mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Actions for Ana Kaya" }));
    expect(await screen.findByRole("menuitem", { name: "Edit" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Switch off" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Remove" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Resend invite" })).toBeNull();
  });

  it("an invited member's menu has Resend invite", async () => {
    mockApi([owner, member({ ...invited, can_resend: true })]);
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Actions for Ben Okafor" }));
    expect(await screen.findByRole("menuitem", { name: "Resend invite" })).toBeInTheDocument();
  });

  it("a switched-off member's menu has Switch on", async () => {
    mockApi();
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Actions for Dev Shah" }));
    expect(await screen.findByRole("menuitem", { name: "Switch on" })).toBeInTheDocument();
  });

  it("View activity is in a row's menu with audit.view, even where nothing else can be done, and absent without it", async () => {
    mockApi([owner, ana]);
    const first = render();
    await first.user.click(await screen.findByRole("button", { name: "Actions for Owner Person" }));
    await first.user.click(await screen.findByRole("menuitem", { name: "View activity" }));
    expect(first.router.state.location.pathname).toBe("/audit/people/2");
    first.unmount();

    const second = render(withCaps(makeMe("admin"), { remove: ["audit.view"] }));
    await second.user.click(await screen.findByRole("button", { name: "Actions for Ana Kaya" }));
    await screen.findByRole("menuitem", { name: "Switch off" });
    expect(screen.queryByRole("menuitem", { name: "View activity" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Actions for Owner Person" })).toBeNull();
  });

  it("a row with nothing to do has no menu button", async () => {
    mockApi([member({ user_id: 1, full_name: "Me Myself", can_manage: false, can_resend: false }), ana]);
    render(withCaps(makeMe("owner"), { remove: ["audit.view"] }));
    await screen.findByText("Me Myself");
    expect(screen.getByText("(you)")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Actions for Me Myself" })).toBeNull();
    expect(screen.getByRole("button", { name: "Actions for Ana Kaya" })).toBeInTheDocument();
  });

  it("Edit opens the member dialog, and Escape returns focus to the row's menu button", async () => {
    mockApi();
    const { user } = render();
    const button = await screen.findByRole("button", { name: "Actions for Ana Kaya" });
    await user.click(button);
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(button).toHaveFocus());
  });

  it("Remove asks, and confirming sends the DELETE", async () => {
    mockApi();
    const deleted: string[] = [];
    server.use(
      http.delete("/api/tenants/:id/members/:userId", ({ params }) => {
        deleted.push(String(params.userId));
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = render();
    await user.click(await screen.findByRole("button", { name: "Actions for Ana Kaya" }));
    await user.click(await screen.findByRole("menuitem", { name: "Remove" }));
    expect(deleted).toEqual([]);
    await user.click(await screen.findByRole("button", { name: "Remove" }));
    await waitFor(() => expect(deleted).toEqual(["5"]));
  });

  it("Sort by Name sorts A to Z", async () => {
    mockApi();
    const { user } = render();
    await screen.findByText("Ana Kaya");
    expect(screen.getByText("Sort by")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Name/ }));
    const names = screen.getAllByRole("listitem").map((li) => li.textContent ?? "");
    const order = ["Ana Kaya", "Ben Okafor", "Cara Lim", "Dev Shah", "Owner Person"].map((n) => names.findIndex((t) => t.includes(n)));
    expect(order).toEqual([...order].sort((a, b) => a - b));
    expect(order[0]).toBeGreaterThanOrEqual(0);
  });

  it("keeps the table from 768 px up", async () => {
    resetWidth();
    setWidth(1024);
    mockApi();
    render();
    expect(await screen.findByRole("table", { name: "Members" })).toBeInTheDocument();
  });
});

describe("MembersPage: Invite someone tap target", () => {
  afterEach(() => resetWidth());

  it.each([
    [375, true],
    [1024, false],
  ])("at %i px, min-h-11 is %s", async (width, expected) => {
    setWidth(width);
    mockApi();
    render();
    const button = await screen.findByRole("button", { name: "Invite someone" });
    expect(button.classList.contains("min-h-11")).toBe(expected);
  });
});

describe("MembersPage: View activity (#71)", () => {
  it("opens a person's activity for someone who can view the audit log, even on rows they can't manage", async () => {
    mockApi();
    const { user, router } = render();
    await user.click(await screen.findByRole("button", { name: "More actions for Owner Person" }));
    await user.click(await screen.findByRole("menuitem", { name: "View activity" }));
    expect(router.state.location.pathname).toBe("/audit/people/2");
  });

  it("is absent without audit.view", async () => {
    mockApi();
    const { user } = render(withCaps(makeMe("admin"), { remove: ["audit.view"] }));
    await user.click(await screen.findByRole("button", { name: "More actions for Ana Kaya" }));
    await screen.findByRole("menuitem", { name: "Switch off" });
    expect(screen.queryByRole("menuitem", { name: "View activity" })).toBeNull();
  });
});
