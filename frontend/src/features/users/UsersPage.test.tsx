import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeAccount, makeMe, renderPage } from "@/test/render";
import type { Account } from "@/types/api";
import { UsersPage } from "./UsersPage";

const STRONG_PASSWORD = "Correct-Horse-9";

const accounts: Account[] = [
  makeAccount({ id: 1, full_name: "Sam Super", email: "super_admin@example.com", is_super_admin: true, organisations: 0 }),
  makeAccount({ id: 5, full_name: "Ana Kaya", email: "ana@harbourline.test", organisations: 2 }),
  makeAccount({ id: 6, full_name: "Ben Okafor", email: "ben@bluebay.test", organisations: 1, is_active: false, last_login_at: null }),
];

function mockAccounts(list: Account[] = accounts) {
  const deleted: string[] = [];
  const posted: unknown[] = [];
  const put: unknown[] = [];
  server.use(
    http.get("/api/users", () => HttpResponse.json(list)),
    http.delete("/api/users/:id", ({ request }) => {
      deleted.push(new URL(request.url).pathname);
      return new HttpResponse(null, { status: 204 });
    }),
    http.delete("/api/users/:id/permanent", ({ request }) => {
      deleted.push(new URL(request.url).pathname);
      return new HttpResponse(null, { status: 204 });
    }),
    http.post("/api/users", async ({ request }) => {
      posted.push(await request.json());
      return HttpResponse.json(makeAccount({ id: 9, is_super_admin: true }), { status: 201 });
    }),
    http.put("/api/users/:id", async ({ request }) => {
      put.push(await request.json());
      return HttpResponse.json(list[1]);
    }),
  );
  return { deleted, posted, put };
}

async function renderAccounts() {
  const utils = renderPage(<UsersPage />, { path: "/settings/accounts", me: makeMe("super_admin") });
  await screen.findByRole("table", { name: "Accounts" });
  return utils;
}

describe("Accounts", () => {
  it("lists every account with its number of organisations", async () => {
    mockAccounts();
    await renderAccounts();
    expect(screen.getByRole("heading", { level: 1, name: "Accounts" })).toBeInTheDocument();
    expect(within(screen.getByRole("row", { name: /ana@harbourline.test/ })).getByText("2")).toBeInTheDocument();
    const own = screen.getByRole("row", { name: /Sam Super/ });
    expect(within(own).getByText("Operator")).toBeInTheDocument();
    expect(within(own).getByText("(you)")).toBeInTheDocument();
    expect(within(own).queryByRole("button")).not.toBeInTheDocument();
    expect(within(screen.getByRole("row", { name: /Ben Okafor/ })).getByText("Inactive")).toBeInTheDocument();
  });

  it("switches an account off everywhere after a warning", async () => {
    const { deleted } = mockAccounts();
    const { user } = await renderAccounts();
    await user.click(screen.getByRole("button", { name: "Actions for Ana Kaya" }));
    await user.click(await screen.findByRole("menuitem", { name: "Switch off everywhere" }));
    expect(await screen.findByText("They'll be signed out of every organisation.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Switch off" }));
    await waitFor(() => expect(deleted).toEqual(["/api/users/5"]));
  });

  it("shows why an account can't be switched off", async () => {
    mockAccounts();
    server.use(
      http.delete("/api/users/:id", () =>
        HttpResponse.json({ detail: "Every organisation needs an owner. Make someone else an owner first." }, { status: 409 }),
      ),
    );
    const { user } = await renderAccounts();
    await user.click(screen.getByRole("button", { name: "Actions for Ana Kaya" }));
    await user.click(await screen.findByRole("menuitem", { name: "Switch off everywhere" }));
    await user.click(await screen.findByRole("button", { name: "Switch off" }));
    expect(await screen.findByText("Every organisation needs an owner. Make someone else an owner first.")).toBeInTheDocument();
  });

  it("adds an operator with a password", async () => {
    const { posted } = mockAccounts();
    const { user } = await renderAccounts();
    await user.click(screen.getByRole("button", { name: "Add an operator" }));
    const dialog = await screen.findByRole("dialog", { name: "Add an operator" });
    await user.type(within(dialog).getByLabelText("Full name"), "Omar Operator");
    await user.type(within(dialog).getByLabelText("Email"), "omar@keevah.test");
    await user.type(within(dialog).getByLabelText("Password"), STRONG_PASSWORD);
    await user.click(within(dialog).getByRole("button", { name: "Add operator" }));
    await waitFor(() =>
      expect(posted).toEqual([{ email: "omar@keevah.test", full_name: "Omar Operator", password: STRONG_PASSWORD, phone: null }]),
    );
  });

  it("edits an account, sending the email only when it changed", async () => {
    const { put } = mockAccounts();
    const { user } = await renderAccounts();
    await user.click(screen.getByRole("button", { name: "Actions for Ana Kaya" }));
    await user.click(await screen.findByRole("menuitem", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit Ana Kaya" });
    const name = within(dialog).getByLabelText("Full name");
    await user.clear(name);
    await user.type(name, "Ana Kaya-Lim");
    await user.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(put).toEqual([{ full_name: "Ana Kaya-Lim", phone: null }]));
  });

  it("filters to operators", async () => {
    mockAccounts();
    const { user } = await renderAccounts();
    await user.click(screen.getByRole("combobox", { name: "Filter by kind" }));
    await user.click(await screen.findByRole("option", { name: "Operators" }));
    expect(screen.queryByRole("row", { name: /Ana Kaya/ })).not.toBeInTheDocument();
    expect(screen.getByRole("row", { name: /Sam Super/ })).toBeInTheDocument();
  });

  it("permanently deletes another operator after confirmation", async () => {
    const list = [
      ...accounts,
      makeAccount({ id: 9, full_name: "Omar Operator", email: "omar@keevah.test", is_super_admin: true, organisations: 0 }),
    ];
    const { deleted } = mockAccounts(list);
    const { user } = await renderAccounts();
    await user.click(screen.getByRole("button", { name: "Actions for Omar Operator" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete" }));
    expect(await screen.findByText("This permanently removes the account and all its memberships. This cannot be undone.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Delete account" }));
    await waitFor(() => expect(deleted).toEqual(["/api/users/9/permanent"]));
  });
});

describe("Accounts: View activity (#71)", () => {
  it("opens a person's activity", async () => {
    mockAccounts();
    const utils = renderPage(<UsersPage />, { path: "/settings/accounts", me: makeMe("super_admin") });
    await screen.findByRole("table", { name: "Accounts" });
    await utils.user.click(screen.getByRole("button", { name: "Actions for Ana Kaya" }));
    await utils.user.click(await screen.findByRole("menuitem", { name: "View activity" }));
    expect(utils.router.state.location.pathname).toBe("/audit/people/5");
  });
});
