import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { RouteObject } from "react-router";
import { LegacyRedirect } from "@/components/layout/LegacyRedirect";
import { server } from "@/test/msw";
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
