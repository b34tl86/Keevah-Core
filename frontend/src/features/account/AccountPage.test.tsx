import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { DeviceSession } from "./api";
import { AccountPage } from "./AccountPage";

const CURRENT = "Old-Passw0rd!x";
const NEW = "N3w-Passw0rd!xy";

const devices: DeviceSession[] = [
  { id: "aaa", created_at: "2026-10-23T08:00:00", last_used_at: "2026-10-23T09:00:00", current: true },
  { id: "bbb", created_at: "2026-10-20T08:00:00", last_used_at: "2026-10-21T09:00:00", current: false },
];

function mockSessions(list: DeviceSession[] = devices) {
  server.use(http.get("/auth/sessions", () => HttpResponse.json(list)));
}

async function renderAccount() {
  const utils = renderPage(<AccountPage />, { path: "/account", me: makeMe("admin") });
  await screen.findByRole("list", { name: "Signed-in devices" });
  return utils;
}

async function fillPassword(user: ReturnType<typeof renderPage>["user"], current: string, next: string, confirm = next) {
  await user.type(screen.getByLabelText("Current password"), current);
  await user.type(screen.getByLabelText("New password"), next);
  await user.type(screen.getByLabelText("Confirm new password"), confirm);
  await user.click(screen.getByRole("button", { name: "Change password" }));
}

describe("AccountPage", () => {
  it("shows the profile and marks this browser among signed-in devices", async () => {
    mockSessions();
    await renderAccount();
    expect(screen.getByRole("heading", { level: 1, name: "My account" })).toBeInTheDocument();
    const profile = screen.getByRole("region", { name: "Profile" });
    expect(within(profile).getByText("Acme Corp")).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Signed-in devices" });
    expect(within(list).getByText("This browser")).toBeInTheDocument();
    expect(within(list).getByText("Current")).toBeInTheDocument();
    expect(within(list).getByText("Another device")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out other devices" })).toBeEnabled();
  });

  it("changes the password with the current one and clears the form", async () => {
    mockSessions();
    let body: unknown;
    server.use(
      http.post("/auth/password", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ message: "ok" });
      }),
    );
    const { user } = await renderAccount();
    await fillPassword(user, CURRENT, NEW);
    expect(await screen.findByText("Password changed. Your other devices have been signed out.")).toBeInTheDocument();
    expect(body).toEqual({ current_password: CURRENT, new_password: NEW });
    expect(screen.getByLabelText("Current password")).toHaveValue("");
  });

  it("shows a wrong current password on that field", async () => {
    mockSessions();
    server.use(
      http.post("/auth/password", () => HttpResponse.json({ detail: "Your current password is incorrect" }, { status: 400 })),
    );
    const { user } = await renderAccount();
    await fillPassword(user, "Not-My-Passw0rd!", NEW);
    expect(await screen.findByText("Your current password is incorrect")).toBeInTheDocument();
    expect(screen.getByLabelText("Current password")).toHaveAttribute("aria-invalid", "true");
  });

  it("checks the new password locally before sending anything", async () => {
    mockSessions();
    let sent = false;
    server.use(
      http.post("/auth/password", () => {
        sent = true;
        return HttpResponse.json({ message: "ok" });
      }),
    );
    const { user } = await renderAccount();
    await fillPassword(user, CURRENT, NEW, "Something-Else1!");
    expect(await screen.findByText("The passwords don't match.")).toBeInTheDocument();
    await user.clear(screen.getByLabelText("New password"));
    await user.type(screen.getByLabelText("New password"), "short");
    await user.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText(/Password needs/)).toBeInTheDocument();
    expect(sent).toBe(false);
  });

  it("asks before signing out other devices, then reports how many", async () => {
    mockSessions();
    let posted = false;
    server.use(
      http.post("/auth/sessions/revoke-others", () => {
        posted = true;
        return HttpResponse.json({ ended: 1 });
      }),
    );
    const { user } = await renderAccount();
    await user.click(screen.getByRole("button", { name: "Sign out other devices" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Sign out your other devices?" });
    await user.click(within(dialog).getByRole("button", { name: "Sign out other devices" }));
    expect(await screen.findByText("Signed out 1 other device.")).toBeInTheDocument();
    expect(posted).toBe(true);
  });

  it("can't sign out other devices when this is the only one", async () => {
    mockSessions(devices.slice(0, 1));
    await renderAccount();
    await waitFor(() => expect(screen.getByRole("button", { name: "Sign out other devices" })).toBeDisabled());
  });
});
