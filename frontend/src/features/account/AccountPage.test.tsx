import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it } from "vitest";
import { resetWidth, setWidth } from "@/test/width";
import { ME_KEY } from "@/auth/auth";
import { fieldError, server } from "@/test/msw";
import { routes as appRoutes } from "@/router";
import { makeMe, renderPage, renderRoutes } from "@/test/render";
import type { Me } from "@/types/api";
import type { ActivityEntry, DeviceSession, TwoStepStatus } from "./api";
import { AccountPage } from "./AccountPage";

const CURRENT = "Old-Passw0rd!x";
const NEW = "N3w-Passw0rd!xy";
const ME = makeMe("admin");
const OPERATOR = makeMe("super_admin");

const devices: DeviceSession[] = [
  {
    id: "aaa",
    created_at: "2026-10-23T08:00:00",
    last_used_at: "2026-10-23T09:00:00",
    current: true,
    device: "Firefox on macOS",
    ip: "10.0.0.1",
  },
  {
    id: "bbb",
    created_at: "2026-10-20T08:00:00",
    last_used_at: "2026-10-21T09:00:00",
    current: false,
    device: "Chrome on Windows",
    ip: "203.0.113.9",
  },
  { id: "ccc", created_at: "2026-10-01T08:00:00", last_used_at: "2026-10-02T09:00:00", current: false, device: null, ip: null },
];

const twoStepOff: TwoStepStatus = { enabled: false, enrolled_at: null, recovery_codes_remaining: 0, required: false };

const activity: ActivityEntry[] = [
  { id: 3, at: "2026-10-23T08:00:00", action: "auth.login", outcome: "success", summary: "Signed in", ip: "10.0.0.1", device: "Firefox on macOS" },
  {
    id: 2,
    at: "2026-10-22T21:14:00",
    action: "auth.login_failed",
    outcome: "failure",
    summary: "Sign-in attempt with a wrong password",
    ip: "198.51.100.4",
    device: null,
  },
  { id: 1, at: "2026-10-22T09:00:00", action: "auth.login_blocked", outcome: "denied", summary: "Sign-in while locked out", ip: null, device: null },
];

function mockAccount({
  sessions = devices,
  twoStep = twoStepOff,
  entries = activity,
}: { sessions?: DeviceSession[]; twoStep?: TwoStepStatus; entries?: ActivityEntry[] } = {}) {
  server.use(
    http.get("/auth/sessions", () => HttpResponse.json(sessions)),
    http.get("/auth/two-step", () => HttpResponse.json(twoStep)),
    http.get("/auth/activity", () => HttpResponse.json(entries)),
    http.get("/auth/report-emails", () => HttpResponse.json([])),
  );
}

async function renderAccount(me: Me = ME) {
  const utils = renderPage(<AccountPage />, { path: "/account", me });
  await screen.findByRole("list", { name: "Signed-in devices" });
  return utils;
}

type User = ReturnType<typeof renderPage>["user"];

async function fillPassword(user: User, current: string, next: string, confirm = next) {
  const section = screen.getByRole("region", { name: "Password" });
  await user.type(within(section).getByLabelText("Current password"), current);
  await user.type(within(section).getByLabelText("New password"), next);
  await user.type(within(section).getByLabelText("Confirm new password"), confirm);
  await user.click(within(section).getByRole("button", { name: "Change password" }));
}

async function openEmailDialog(user: User) {
  await user.click(screen.getByRole("button", { name: "Change email" }));
  return screen.findByRole("dialog", { name: "Change email address" });
}

describe("AccountPage", () => {
  it("shows the profile, the sections in order, and marks this browser among signed-in devices", async () => {
    mockAccount();
    await renderAccount();
    expect(screen.getByRole("heading", { level: 1, name: "My account" })).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Profile",
      "Your extension",
      "Live call alerts",
      "Reports emailed to me",
      "Password",
      "Two-step sign-in",
      "Signed-in devices",
      "Recent activity",
    ]);
    expect(
      screen.getByText(
        "Keevah records what you open and change in the dashboard, so your organisation's admins can see it in the Audit log.",
      ),
    ).toBeInTheDocument();
    const profile = screen.getByRole("region", { name: "Profile" });
    expect(within(profile).getByLabelText("Name")).toHaveValue("Ada Admin");
    expect(within(profile).getByText("admin@example.com")).toBeInTheDocument();
    expect(within(profile).getByText("Acme Corp")).toBeInTheDocument();
    expect(within(profile).getByRole("button", { name: "Save" })).toBeDisabled();

    const list = screen.getByRole("list", { name: "Signed-in devices" });
    const rows = within(list).getAllByRole("listitem");
    expect(within(rows[0]!).getByText("This browser")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("Current")).toBeInTheDocument();
    expect(within(rows[0]!).queryByRole("button")).not.toBeInTheDocument();
    expect(within(rows[1]!).getByText("Chrome on Windows")).toBeInTheDocument();
    expect(within(rows[1]!).getByText(/· 203\.0\.113\.9$/)).toBeInTheDocument();
    expect(within(rows[2]!).getByText("Unknown device")).toBeInTheDocument();
    expect(within(rows[2]!).getByText(/^Signed in .* · last active [^·]*$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out other devices" })).toBeEnabled();
    expect(screen.queryByText(/7 days/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Device names aren't recorded/)).not.toBeInTheDocument();
  });

  describe("summary", () => {
    it("answers at a glance and links to the section that changes each thing", async () => {
      mockAccount();
      await renderAccount();
      const twoStep = screen.getByRole("link", { name: /Two-step sign-in/ });
      expect(twoStep).toHaveAttribute("href", "#two-step");
      expect(await within(twoStep).findByText("Off")).toBeInTheDocument();
      expect(within(twoStep).getByText(/stolen password/)).toBeInTheDocument();
      const devicesTile = screen.getByRole("link", { name: /Signed-in devices/ });
      expect(devicesTile).toHaveAttribute("href", "#devices");
      expect(await within(devicesTile).findByText("3 devices")).toBeInTheDocument();
      expect(within(devicesTile).getByText("Firefox on macOS")).toBeInTheDocument();
      const last = screen.getByRole("link", { name: /Last sign-in/ });
      expect(last).toHaveAttribute("href", "#activity");
      expect(await within(last).findByText("23 Oct 2026, 08:00")).toBeInTheDocument();
    });

    it("says On, without a warning, when two-step sign-in is on", async () => {
      mockAccount({ twoStep: { ...twoStepOff, enabled: true } });
      await renderAccount();
      const tile = screen.getByRole("link", { name: /Two-step sign-in/ });
      expect(await within(tile).findByText("On")).toBeInTheDocument();
      expect(within(tile).queryByText(/stolen password/)).not.toBeInTheDocument();
    });
  });

  describe("extension", () => {
    it("saves my extension in my organisation, and refuses one that isn't digits", async () => {
      mockAccount();
      const sent: Array<{ url: string; body: unknown }> = [];
      server.use(
        http.put("/auth/organisations/:id/extension", async ({ request }) => {
          const body = (await request.json()) as { extension: string | null };
          sent.push({ url: new URL(request.url).pathname, body });
          const updated = { ...ME, memberships: ME.memberships.map((m) => ({ ...m, extension: body.extension })) };
          return HttpResponse.json(updated);
        }),
      );
      const { user } = await renderAccount();
      const section = screen.getByRole("region", { name: "Your extension" });
      const field = within(section).getByLabelText("My extension in Acme Corp");
      await user.type(field, "2a");
      await user.click(within(section).getByRole("button", { name: "Save" }));
      expect(await within(section).findByText("Use digits only, like 204.")).toBeInTheDocument();
      await user.clear(field);
      await user.type(field, "204");
      await user.click(within(section).getByRole("button", { name: "Save" }));
      await waitFor(() => expect(sent).toEqual([{ url: "/auth/organisations/7/extension", body: { extension: "204" } }]));
    });

    it("isn't shown to operators", async () => {
      mockAccount();
      await renderAccount(makeMe("super_admin"));
      expect(screen.queryByRole("region", { name: "Your extension" })).not.toBeInTheDocument();
    });
  });

  describe("time zone", () => {
    it("is only for super admins", async () => {
      mockAccount();
      await renderAccount();
      expect(screen.queryByRole("region", { name: "Time zone" })).not.toBeInTheDocument();
    });

    it("saves a zone, and offers the browser's with one click", async () => {
      mockAccount();
      const browser = Intl.DateTimeFormat().resolvedOptions().timeZone;
      const chosen = browser === "Asia/Dubai" ? "Europe/London" : "Asia/Dubai";
      let body: unknown;
      server.use(
        http.put("/auth/profile", async ({ request }) => {
          body = await request.json();
          return HttpResponse.json({ ...OPERATOR, time_zone: (body as { time_zone: string }).time_zone, own_time_zone: (body as { time_zone: string }).time_zone });
        }),
      );
      const { user } = await renderAccount(OPERATOR);
      const section = screen.getByRole("region", { name: "Time zone" });
      const select = within(section).getByLabelText("My time zone");
      expect(select).toHaveValue("UTC");
      expect(within(section).getByRole("button", { name: "Save" })).toBeDisabled();

      await user.selectOptions(select, chosen);
      await user.click(within(section).getByRole("button", { name: "Save" }));
      expect(await screen.findByText("Time zone saved.")).toBeInTheDocument();
      expect(body).toEqual({ time_zone: chosen });

      await user.click(within(section).getByRole("button", { name: `Use ${browser.replaceAll("_", " ")}` }));
      expect(select).toHaveValue(browser);
      await user.click(within(section).getByRole("button", { name: "Save" }));
      await waitFor(() => expect(body).toEqual({ time_zone: browser }));
    });
  });

  describe("profile", () => {
    it("saves the name and phone, and updates the signed-in user everywhere", async () => {
      mockAccount();
      let body: unknown;
      server.use(
        http.put("/auth/profile", async ({ request }) => {
          body = await request.json();
          return HttpResponse.json({ ...ME, full_name: "Ada Lovelace", phone: "+971501234567" });
        }),
      );
      const { user, queryClient } = await renderAccount();
      const profile = screen.getByRole("region", { name: "Profile" });
      const save = within(profile).getByRole("button", { name: "Save" });
      expect(within(profile).getByLabelText(/^Phone/)).toHaveAccessibleDescription(
        "Include the country code, for example +971 50 123 4567.",
      );

      await user.clear(within(profile).getByLabelText("Name"));
      await user.type(within(profile).getByLabelText("Name"), "  Ada Lovelace ");
      await user.type(within(profile).getByLabelText(/^Phone/), "+971 50-123 4567");
      expect(save).toBeEnabled();
      await user.click(save);

      expect(await screen.findByText("Profile saved.")).toBeInTheDocument();
      expect(body).toEqual({ full_name: "Ada Lovelace", phone: "+971501234567" });
      expect(queryClient.getQueryData<Me>(ME_KEY)).toMatchObject({ full_name: "Ada Lovelace", phone: "+971501234567" });
      expect(within(profile).getByLabelText(/^Phone/)).toHaveValue("+971501234567");
      expect(save).toBeDisabled();
    });

    it("clears the phone with a blank field", async () => {
      mockAccount();
      let body: unknown;
      server.use(
        http.put("/auth/profile", async ({ request }) => {
          body = await request.json();
          return HttpResponse.json({ ...ME, phone: null });
        }),
      );
      const { user } = await renderAccount({ ...ME, phone: "+971501234567" });
      const profile = screen.getByRole("region", { name: "Profile" });
      await user.clear(within(profile).getByLabelText(/^Phone/));
      await user.click(within(profile).getByRole("button", { name: "Save" }));
      expect(await screen.findByText("Profile saved.")).toBeInTheDocument();
      expect(body).toEqual({ full_name: "Ada Admin", phone: null });
    });

    it("checks the phone locally, and shows the server's phone error on that field", async () => {
      mockAccount();
      let calls = 0;
      server.use(
        http.put("/auth/profile", () => {
          calls += 1;
          return HttpResponse.json(
            { detail: [{ loc: ["body", "phone"], msg: "Value error, That number can't be reached.", type: "value_error" }] },
            { status: 422 },
          );
        }),
      );
      const { user, queryClient } = await renderAccount();
      const profile = screen.getByRole("region", { name: "Profile" });
      const phone = within(profile).getByLabelText(/^Phone/);

      await user.type(phone, "050 123");
      await user.click(within(profile).getByRole("button", { name: "Save" }));
      expect(await within(profile).findByText("Enter the number with its country code, like +971 50 123 4567.")).toBeInTheDocument();
      expect(calls).toBe(0);

      await user.clear(phone);
      await user.type(phone, "+971501234567");
      await user.click(within(profile).getByRole("button", { name: "Save" }));
      expect(await within(profile).findByText("That number can't be reached.")).toBeInTheDocument();
      expect(phone).toHaveAttribute("aria-invalid", "true");
      expect(phone).toHaveFocus();
      expect(calls).toBe(1);
      expect(queryClient.getQueryData<Me>(ME_KEY)?.phone).toBeNull();
    });
  });

  describe("email", () => {
    it("changes it at once when no code is needed, and refreshes the signed-in user", async () => {
      mockAccount();
      let body: unknown;
      server.use(
        http.post("/auth/email/request", async ({ request }) => {
          body = await request.json();
          return HttpResponse.json({ status: "changed" });
        }),
        http.get("/auth/me", () => HttpResponse.json({ ...ME, email: "ada@new.example" })),
      );
      const { user, queryClient } = await renderAccount();
      const dialog = await openEmailDialog(user);
      await user.type(within(dialog).getByLabelText("New email address"), " Ada@New.example ");
      await user.type(within(dialog).getByLabelText("Current password"), CURRENT);
      await user.click(within(dialog).getByRole("button", { name: "Show password" }));
      expect(within(dialog).getByLabelText("Current password")).toHaveAttribute("type", "text");
      await user.click(within(dialog).getByRole("button", { name: "Change email" }));

      expect(await screen.findByText("Email address changed. Other devices have been signed out.")).toBeInTheDocument();
      expect(body).toEqual({ new_email: "Ada@New.example", current_password: CURRENT });
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(queryClient.getQueryData<Me>(ME_KEY)?.email).toBe("ada@new.example");
      expect(within(screen.getByRole("region", { name: "Profile" })).getByText("ada@new.example")).toBeInTheDocument();
    });

    it("confirms with the code sent to the new address", async () => {
      mockAccount();
      let code: unknown;
      server.use(
        http.post("/auth/email/request", () => HttpResponse.json({ status: "code_sent" })),
        http.post("/auth/email/confirm", async ({ request }) => {
          code = ((await request.json()) as { code: string }).code;
          if (code !== "246810") return fieldError("code", "That code isn't right.");
          return HttpResponse.json({ ...ME, email: "ada@new.example" });
        }),
      );
      const { user, queryClient } = await renderAccount();
      const first = await openEmailDialog(user);
      await user.type(within(first).getByLabelText("New email address"), "ada@new.example");
      await user.type(within(first).getByLabelText("Current password"), CURRENT);
      await user.click(within(first).getByRole("button", { name: "Change email" }));

      const dialog = await screen.findByRole("dialog", { name: "Check your email" });
      expect(dialog).toHaveTextContent("We sent a 6-digit code to ada@new.example. It works for 15 minutes.");
      const field = within(dialog).getByLabelText("Code from the email");
      expect(field).toHaveFocus();
      await user.type(field, "111111");
      await user.click(within(dialog).getByRole("button", { name: "Confirm" }));
      expect(await within(dialog).findByText("That code isn't right.")).toBeInTheDocument();
      expect(field).toHaveAttribute("aria-invalid", "true");
      expect(field).toHaveFocus();

      await user.clear(field);
      await user.type(field, "246810");
      await user.click(within(dialog).getByRole("button", { name: "Confirm" }));
      expect(await screen.findByText("Email address changed. Other devices have been signed out.")).toBeInTheDocument();
      expect(code).toBe("246810");
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(queryClient.getQueryData<Me>(ME_KEY)?.email).toBe("ada@new.example");
    });

    it("goes back from the code step with the address kept", async () => {
      mockAccount();
      server.use(http.post("/auth/email/request", () => HttpResponse.json({ status: "code_sent" })));
      const { user } = await renderAccount();
      const first = await openEmailDialog(user);
      await user.type(within(first).getByLabelText("New email address"), "ada@new.example");
      await user.type(within(first).getByLabelText("Current password"), CURRENT);
      await user.click(within(first).getByRole("button", { name: "Change email" }));
      const second = await screen.findByRole("dialog", { name: "Check your email" });
      await user.click(within(second).getByRole("button", { name: "Back" }));
      const again = await screen.findByRole("dialog", { name: "Change email address" });
      expect(within(again).getByLabelText("New email address")).toHaveValue("ada@new.example");
      expect(within(again).getByLabelText("New email address")).toHaveFocus();
      expect(within(again).getByLabelText("Current password")).toHaveValue("");
    });

    it("shows an address someone else has on the email field, and a wrong password on the password field", async () => {
      mockAccount();
      server.use(
        http.post("/auth/email/request", async ({ request }) => {
          const { current_password } = (await request.json()) as { current_password: string };
          return current_password === CURRENT
            ? fieldError("new_email", "That email address is already used by another account.", 409)
            : fieldError("current_password", "Your current password is incorrect");
        }),
      );
      const { user } = await renderAccount();
      const dialog = await openEmailDialog(user);
      const email = within(dialog).getByLabelText("New email address");
      const password = within(dialog).getByLabelText("Current password");
      await user.type(email, "taken@example.com");
      await user.type(password, CURRENT);
      await user.click(within(dialog).getByRole("button", { name: "Change email" }));
      expect(await within(dialog).findByText("That email address is already used by another account.")).toBeInTheDocument();
      expect(email).toHaveAttribute("aria-invalid", "true");
      expect(email).toHaveAccessibleDescription("That email address is already used by another account.");
      expect(password).toHaveAttribute("aria-invalid", "false");

      await user.clear(password);
      await user.type(password, "wrong-one");
      await user.click(within(dialog).getByRole("button", { name: "Change email" }));
      expect(await within(dialog).findByText("Your current password is incorrect")).toBeInTheDocument();
      expect(password).toHaveAttribute("aria-invalid", "true");
      expect(password).toHaveFocus();
      expect(within(dialog).queryByText("Please fix the highlighted fields.")).not.toBeInTheDocument();
    });

    it("shows the address you already have on the email field", async () => {
      mockAccount();
      server.use(http.post("/auth/email/request", () => fieldError("new_email", "That's already your email address.")));
      const { user } = await renderAccount();
      const dialog = await openEmailDialog(user);
      const email = within(dialog).getByLabelText("New email address");
      await user.type(email, ME.email);
      await user.type(within(dialog).getByLabelText("Current password"), CURRENT);
      await user.click(within(dialog).getByRole("button", { name: "Change email" }));
      expect(await within(dialog).findByText("That's already your email address.")).toBeInTheDocument();
      expect(email).toHaveAttribute("aria-invalid", "true");
      expect(email).toHaveFocus();
      expect(within(dialog).getByLabelText("Current password")).toHaveAttribute("aria-invalid", "false");
    });

    it("shows a failed email in the banner", async () => {
      mockAccount();
      server.use(
        http.post("/auth/email/request", () =>
          HttpResponse.json({ detail: "We couldn't send the email. Try again later." }, { status: 502 }),
        ),
      );
      const { user } = await renderAccount();
      const dialog = await openEmailDialog(user);
      await user.type(within(dialog).getByLabelText("New email address"), "ada@new.example");
      await user.type(within(dialog).getByLabelText("Current password"), CURRENT);
      await user.click(within(dialog).getByRole("button", { name: "Change email" }));
      expect(await within(dialog).findByRole("alert")).toHaveTextContent("We couldn't send the email. Try again later.");
    });
  });

  describe("password", () => {
    it("changes the password with the current one and clears the form", async () => {
      mockAccount();
      let body: unknown;
      server.use(
        http.post("/auth/password", async ({ request }) => {
          body = await request.json();
          return HttpResponse.json({ message: "ok" });
        }),
      );
      const { user } = await renderAccount();
      const section = screen.getByRole("region", { name: "Password" });
      await user.click(within(section).getAllByRole("button", { name: "Show password" })[0]!);
      await fillPassword(user, CURRENT, NEW);
      expect(await screen.findByText("Password changed. Your other devices have been signed out.")).toBeInTheDocument();
      expect(body).toEqual({ current_password: CURRENT, new_password: NEW });
      const current = within(section).getByLabelText("Current password");
      expect(current).toHaveValue("");
      // Hidden again for the next time.
      expect(current).toHaveAttribute("type", "password");
      expect(within(section).queryByRole("button", { name: "Hide password" })).not.toBeInTheDocument();
    });

    it("shows and hides each password on its own", async () => {
      mockAccount();
      const { user } = await renderAccount();
      const section = screen.getByRole("region", { name: "Password" });
      const toggles = within(section).getAllByRole("button", { name: "Show password" });
      expect(toggles).toHaveLength(3);
      await user.click(toggles[1]!);
      expect(toggles[1]).toHaveAccessibleName("Hide password");
      expect(toggles[1]).toHaveAttribute("aria-pressed", "true");
      expect(within(section).getByLabelText("New password")).toHaveAttribute("type", "text");
      expect(within(section).getByLabelText("Current password")).toHaveAttribute("type", "password");
      expect(within(section).getByLabelText("Confirm new password")).toHaveAttribute("type", "password");
    });

    it("shows a wrong current password on that field", async () => {
      mockAccount();
      server.use(
        http.post("/auth/password", () => fieldError("current_password", "Your current password is incorrect")),
      );
      const { user } = await renderAccount();
      await fillPassword(user, "Not-My-Passw0rd!", NEW);
      expect(await screen.findByText("Your current password is incorrect")).toBeInTheDocument();
      const current = within(screen.getByRole("region", { name: "Password" })).getByLabelText("Current password");
      expect(current).toHaveAttribute("aria-invalid", "true");
      expect(current).toHaveFocus();
      expect(screen.queryByText("Please fix the highlighted fields.")).not.toBeInTheDocument();
    });

    it("checks the new password locally before sending anything", async () => {
      mockAccount();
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
  });

  describe("devices", () => {
    it("asks before signing out other devices, then reports how many", async () => {
      mockAccount();
      let posted = false;
      server.use(
        http.post("/auth/sessions/revoke-others", () => {
          posted = true;
          return HttpResponse.json({ ended: 2 });
        }),
      );
      const { user } = await renderAccount();
      await user.click(screen.getByRole("button", { name: "Sign out other devices" }));
      const dialog = await screen.findByRole("alertdialog", { name: "Sign out your other devices?" });
      await user.click(within(dialog).getByRole("button", { name: "Sign out other devices" }));
      expect(await screen.findByText("Signed out 2 other devices.")).toBeInTheDocument();
      expect(posted).toBe(true);
    });

    it("can't sign out other devices when this is the only one", async () => {
      mockAccount({ sessions: devices.slice(0, 1) });
      await renderAccount();
      await waitFor(() => expect(screen.getByRole("button", { name: "Sign out other devices" })).toBeDisabled());
    });

    it("signs out one device after asking, then refreshes the list and the activity", async () => {
      let sessions = devices;
      let activityLoads = 0;
      let deleted: string | undefined;
      server.use(
        http.get("/auth/sessions", () => HttpResponse.json(sessions)),
        http.get("/auth/two-step", () => HttpResponse.json(twoStepOff)),
        http.get("/auth/activity", () => {
          activityLoads += 1;
          return HttpResponse.json(activity);
        }),
        http.delete("/auth/sessions/:id", ({ params }) => {
          deleted = params.id as string;
          sessions = devices.filter((s) => s.id !== deleted);
          return HttpResponse.json({ ended: 1 });
        }),
      );
      const { user } = await renderAccount();
      await waitFor(() => expect(activityLoads).toBe(1));

      // Cancelling changes nothing.
      await user.click(screen.getByRole("button", { name: "Sign out Chrome on Windows" }));
      let dialog = await screen.findByRole("alertdialog", { name: "Sign out Chrome on Windows?" });
      expect(dialog).toHaveTextContent("That device will need to sign in again.");
      await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
      expect(deleted).toBeUndefined();

      await user.click(screen.getByRole("button", { name: "Sign out Chrome on Windows" }));
      dialog = await screen.findByRole("alertdialog", { name: "Sign out Chrome on Windows?" });
      await user.click(within(dialog).getByRole("button", { name: "Sign out" }));
      expect(await screen.findByText("Signed out Chrome on Windows.")).toBeInTheDocument();
      expect(deleted).toBe("bbb");
      const list = screen.getByRole("list", { name: "Signed-in devices" });
      await waitFor(() => expect(within(list).queryByText("Chrome on Windows")).not.toBeInTheDocument());
      expect(within(list).getByText("Unknown device")).toBeInTheDocument();
      await waitFor(() => expect(activityLoads).toBe(2));
    });

    it("names a device without a recorded name as an unknown device when signing it out", async () => {
      mockAccount();
      server.use(http.delete("/auth/sessions/:id", () => HttpResponse.json({ ended: 1 })));
      const { user } = await renderAccount();
      await user.click(screen.getByRole("button", { name: "Sign out Unknown device" }));
      const dialog = await screen.findByRole("alertdialog", { name: "Sign out Unknown device?" });
      await user.click(within(dialog).getByRole("button", { name: "Sign out" }));
      expect(await screen.findByText("Signed out Unknown device.")).toBeInTheDocument();
    });
  });

  describe("recent activity", () => {
    it("lists sign-ins and changes, with failed and blocked ones said in words", async () => {
      mockAccount();
      await renderAccount();
      const list = await screen.findByRole("list", { name: "Recent activity" });
      const rows = within(list).getAllByRole("listitem");
      expect(rows).toHaveLength(3);
      expect(rows[0]).toHaveTextContent("Signed in");
      expect(rows[0]).toHaveTextContent("23 Oct 2026, 08:00 · Firefox on macOS · 10.0.0.1");
      expect(within(rows[0]!).queryByText(/Failed|Blocked/)).not.toBeInTheDocument();
      expect(within(rows[1]!).getByText("Sign-in attempt with a wrong password")).toBeInTheDocument();
      expect(within(rows[1]!).getByText("Failed")).toBeInTheDocument();
      expect(rows[1]).toHaveTextContent("22 Oct 2026, 21:14 · 198.51.100.4");
      expect(within(rows[2]!).getByText("Blocked")).toBeInTheDocument();
    });

    it("shows the last three and keeps the rest behind Show all activity", async () => {
      const many: ActivityEntry[] = [5, 4, 3, 2, 1].map((n) => ({
        id: n,
        at: `2026-10-2${n}T08:00:00`,
        action: "auth.login",
        outcome: "success",
        summary: `Signed in ${n}`,
        ip: null,
        device: null,
      }));
      mockAccount({ entries: many });
      const { user } = await renderAccount();
      const list = await screen.findByRole("list", { name: "Recent activity" });
      expect(within(list).getAllByRole("listitem")).toHaveLength(3);
      await user.click(screen.getByRole("button", { name: "Show all activity" }));
      expect(within(list).getAllByRole("listitem")).toHaveLength(5);
      await user.click(screen.getByRole("button", { name: "Show fewer" }));
      expect(within(list).getAllByRole("listitem")).toHaveLength(3);
    });

    it("has no Show all activity button when there are three or fewer", async () => {
      mockAccount();
      await renderAccount();
      await screen.findByRole("list", { name: "Recent activity" });
      expect(screen.queryByRole("button", { name: "Show all activity" })).not.toBeInTheDocument();
    });

    it("says when there's nothing yet", async () => {
      mockAccount({ entries: [] });
      await renderAccount();
      expect(await screen.findByText("No activity yet.")).toBeInTheDocument();
    });

    it("offers a retry when it can't load", async () => {
      mockAccount();
      let fail = true;
      server.use(
        http.get("/auth/activity", () =>
          fail ? HttpResponse.json({ detail: "Boom" }, { status: 500 }) : HttpResponse.json(activity),
        ),
      );
      const { user } = await renderAccount();
      const region = screen.getByRole("region", { name: "Recent activity" });
      expect(await within(region).findByText("Couldn't load your activity")).toBeInTheDocument();
      fail = false;
      await user.click(within(region).getByRole("button", { name: "Try again" }));
      expect(await within(region).findByRole("list", { name: "Recent activity" })).toBeInTheDocument();
    });
  });
});

describe("My account in the app", () => {
  it("sits in Settings, with its menu, for someone who can open Settings", async () => {
    renderRoutes(appRoutes, { me: makeMe("admin"), path: "/account" });
    expect(await screen.findByRole("heading", { level: 1, name: "My account" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Settings" })).toBeInTheDocument();
  });

  it("stands on its own for someone who can't open Settings", async () => {
    renderRoutes(appRoutes, { me: makeMe("staff"), path: "/account" });
    expect(await screen.findByRole("heading", { level: 1, name: "My account" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Settings" })).not.toBeInTheDocument();
  });
});

describe("My account Save buttons", () => {
  afterEach(resetWidth);

  it.each([
    [375, true],
    [1024, false],
  ])("at %i px, min-h-11 is %s", async (width, expected) => {
    setWidth(width);
    mockAccount();
    await renderAccount();
    const saves = screen.getAllByRole("button", { name: "Save" });
    expect(saves.length).toBeGreaterThanOrEqual(2);
    for (const save of saves) expect(save.classList.contains("min-h-11")).toBe(expected);
  });
});
