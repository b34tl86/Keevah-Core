import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { toast } from "sonner";
import { afterEach, describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { ApiToken, ApiTokenInput } from "./api";
import { ApiTokensPage } from "./ApiTokensPage";

afterEach(() => {
  toast.dismiss();
});

function makeToken(overrides: Partial<ApiToken> = {}): ApiToken {
  return {
    id: 1,
    name: "CRM",
    prefix: "kv_0123456789ab",
    scopes: ["calls:read", "messages:read"],
    expires_at: "2099-01-01T00:00:00",
    created_at: "2026-11-01T09:00:00",
    created_by: "Ada Admin",
    last_used_at: null,
    revoked_at: null,
    ...overrides,
  };
}

function mockTokens(tokens: ApiToken[] = [makeToken()]) {
  const base = "/api/tenants/7/api-tokens";
  const sent = { created: [] as ApiTokenInput[], revoked: [] as string[] };
  server.use(
    http.get(base, () => HttpResponse.json(tokens)),
    http.post(base, async ({ request }) => {
      const body = (await request.json()) as ApiTokenInput;
      sent.created.push(body);
      return HttpResponse.json({ ...makeToken({ id: 2, name: body.name }), token: "kv_0123456789ab_secretpart" }, { status: 201 });
    }),
    http.delete(`${base}/:id`, ({ params }) => {
      sent.revoked.push(String(params.id));
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return sent;
}

describe("ApiTokensPage", () => {
  it("lists tokens with what they can do, never the token itself", async () => {
    mockTokens([makeToken(), makeToken({ id: 3, name: "Old CRM", revoked_at: "2026-11-02T09:00:00" })]);
    renderPage(<ApiTokensPage />, { path: "/settings/api-tokens", me: makeMe("admin") });
    const table = await screen.findByRole("table", { name: "API tokens" });
    const crm = within(table).getByRole("row", { name: /^CRM/ });
    expect(within(crm).getByText("Read calls, Read messages")).toBeInTheDocument();
    expect(within(crm).getByText("kv_0123456789ab…")).toBeInTheDocument();
    expect(within(crm).getByText("Active")).toBeInTheDocument();
    const old = within(table).getByRole("row", { name: /Old CRM/ });
    expect(within(old).getByText("Revoked")).toBeInTheDocument();
    expect(within(old).queryByRole("button", { name: /Revoke/ })).not.toBeInTheDocument();
  });

  it("creates a token and shows it once", async () => {
    const sent = mockTokens([]);
    const { user } = renderPage(<ApiTokensPage />, { path: "/settings/api-tokens", me: makeMe("admin") });
    expect(await screen.findByText("No API tokens yet")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Create token" }));
    const dialog = await screen.findByRole("dialog", { name: "Create API token" });
    await user.type(within(dialog).getByLabelText("Name"), "Helpdesk");
    await user.click(within(dialog).getByLabelText("Mark messages returned"));
    await user.selectOptions(within(dialog).getByLabelText("Expires"), "never");
    await user.click(within(dialog).getByRole("button", { name: "Create token" }));

    const shown = await screen.findByRole("dialog", { name: "Copy your API token" });
    expect(within(shown).getByText("kv_0123456789ab_secretpart")).toBeInTheDocument();
    expect(sent.created).toEqual([{ name: "Helpdesk", scopes: ["calls:read", "messages:write"], expires_in_days: null }]);
  });

  it("needs a name and at least one thing it can do", async () => {
    const sent = mockTokens([]);
    const { user } = renderPage(<ApiTokensPage />, { path: "/settings/api-tokens", me: makeMe("admin") });
    await user.click(await screen.findByRole("button", { name: "Create token" }));
    const dialog = await screen.findByRole("dialog", { name: "Create API token" });
    await user.click(within(dialog).getByLabelText("Read calls"));
    await user.click(within(dialog).getByRole("button", { name: "Create token" }));
    expect(await within(dialog).findByText("Give it a name, like the system that uses it.")).toBeInTheDocument();
    expect(within(dialog).getByText("Choose at least one.")).toBeInTheDocument();
    expect(sent.created).toEqual([]);
  });

  it("revokes a token after asking", async () => {
    const sent = mockTokens();
    const { user } = renderPage(<ApiTokensPage />, { path: "/settings/api-tokens", me: makeMe("admin") });
    await user.click(await screen.findByRole("button", { name: "Revoke CRM" }));
    const confirm = await screen.findByRole("alertdialog", { name: "Revoke CRM?" });
    await user.click(within(confirm).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(sent.revoked).toEqual(["1"]));
  });
});
