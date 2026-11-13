import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { fieldError, server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { TwoStepStatus } from "./api";
import { TwoStepSection } from "./TwoStepSection";

vi.mock("@/components/common/QrCode", () => ({ default: () => <div>QR code</div> }));

const PASSWORD = "Old-Passw0rd!x";
const CODES = Array.from({ length: 10 }, (_, i) => `ABCDE-${String(i).padStart(5, "2")}`);
const OFF: TwoStepStatus = { enabled: false, enrolled_at: null, recovery_codes_remaining: 0, required: false };
const ON: TwoStepStatus = { enabled: true, enrolled_at: "2026-10-20T08:00:00", recovery_codes_remaining: 8, required: false };

/** GET /auth/two-step answers with whatever `state.current` is at the time. */
function mockStatus(initial: TwoStepStatus) {
  const state = { current: initial };
  server.use(http.get("/auth/two-step", () => HttpResponse.json(state.current)));
  return state;
}

async function renderSection() {
  const utils = renderPage(<TwoStepSection />, { path: "/account", me: makeMe("admin") });
  await waitFor(() => expect(screen.queryByText(/^(Off\.|On)/)).toBeInTheDocument());
  return utils;
}

describe("TwoStepSection", () => {
  it("explains what it is when it's off", async () => {
    mockStatus(OFF);
    const { user } = await renderSection();
    const region = screen.getByRole("region", { name: "Two-step sign-in" });
    expect(region).toHaveTextContent("Off.");
    // The explanation sits behind the title's "?".
    await user.click(within(region).getByRole("button", { name: "More about Two-step sign-in" }));
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "When it's on, you enter a code from an authenticator app (like Google Authenticator, Microsoft Authenticator or 1Password) after your password.",
    );
    expect(within(region).getByRole("button", { name: "Set up" })).toBeEnabled();
    expect(within(region).queryByRole("status")).not.toBeInTheDocument();
  });

  it("says so when the sign-in policy requires it and it isn't set up", async () => {
    mockStatus({ ...OFF, required: true });
    await renderSection();
    expect(within(screen.getByRole("region", { name: "Two-step sign-in" })).getByRole("status")).toHaveTextContent(
      "The sign-in policy requires two-step sign-in for your role. Set it up now: you'll be signed out soon and asked to set it up at your next sign-in.",
    );
  });

  it("sets it up: password, then scan and confirm a code, then save the recovery codes", async () => {
    const status = mockStatus(OFF);
    let password: unknown;
    let enableCalls = 0;
    server.use(
      http.post("/auth/two-step/setup", async ({ request }) => {
        password = ((await request.json()) as { current_password: string }).current_password;
        if (password !== PASSWORD) return fieldError("current_password", "Your current password is incorrect");
        return HttpResponse.json({ secret: "JBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/Keevah:admin@example.com?secret=JBSWY3DPEHPK3PXP" });
      }),
      http.post("/auth/two-step/enable", async ({ request }) => {
        enableCalls += 1;
        const { code } = (await request.json()) as { code: string };
        if (code !== "123456") return fieldError("code", "That code isn't right. Check the app and try again.");
        status.current = { ...ON, recovery_codes_remaining: 10 };
        return HttpResponse.json({ recovery_codes: CODES });
      }),
    );
    const { user } = await renderSection();
    await user.click(screen.getByRole("button", { name: "Set up" }));

    // a. The password.
    const first = await screen.findByRole("dialog", { name: "Set up two-step sign-in" });
    await user.type(within(first).getByLabelText("Current password"), "wrong");
    await user.click(within(first).getByRole("button", { name: "Continue" }));
    expect(await within(first).findByText("Your current password is incorrect")).toBeInTheDocument();
    expect(within(first).getByLabelText("Current password")).toHaveAttribute("aria-invalid", "true");
    expect(within(first).getByLabelText("Current password")).toHaveFocus();
    await user.clear(within(first).getByLabelText("Current password"));
    await user.type(within(first).getByLabelText("Current password"), PASSWORD);
    await user.click(within(first).getByRole("button", { name: "Continue" }));

    // b. Scan, or type the key, then confirm a code from the app. Focus waits in the code field.
    const scan = await screen.findByRole("dialog", { name: "Scan this with your authenticator app" });
    const code = within(scan).getByLabelText("Code from the app");
    expect(code).toHaveFocus();
    expect(await within(scan).findByText("QR code")).toBeInTheDocument();
    expect(within(scan).getByText("Can't scan it? Enter this key instead")).toBeInTheDocument();
    expect(within(scan).getByText("JBSW Y3DP EHPK 3PXP")).toHaveClass("font-mono");
    await user.click(within(scan).getByRole("button", { name: "Turn on" }));
    expect(await within(scan).findByText("Enter the 6-digit code from your authenticator app.")).toBeInTheDocument();
    expect(enableCalls).toBe(0);
    await user.type(code, "654321");
    await user.click(within(scan).getByRole("button", { name: "Turn on" }));
    expect(await within(scan).findByText("That code isn't right. Check the app and try again.")).toBeInTheDocument();
    expect(code).toHaveAttribute("aria-invalid", "true");
    await user.clear(code);
    await user.type(code, "123456");
    await user.click(within(scan).getByRole("button", { name: "Turn on" }));

    // c. The recovery codes, focused so they're read out first: Done only once they're saved, and Escape doesn't lose them.
    const save = await screen.findByRole("dialog", { name: "Save your recovery codes" });
    const list = within(save).getByRole("list", { name: "Recovery codes" });
    await waitFor(() => expect(list).toHaveFocus());
    expect(within(list).getAllByRole("listitem")).toHaveLength(10);
    expect(within(save).queryByRole("button", { name: "Close" })).not.toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog", { name: "Save your recovery codes" })).toBeInTheDocument();
    const done = within(save).getByRole("button", { name: "Done" });
    expect(done).toBeDisabled();
    await user.click(within(save).getByRole("checkbox", { name: "I've saved these codes somewhere safe" }));
    await user.click(done);

    expect(await screen.findByText("Two-step sign-in is on. Other devices have been signed out.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(await screen.findByText("On since 20 Oct 2026.")).toBeInTheDocument();
    expect(screen.getByText("10 recovery codes left.")).toBeInTheDocument();
  });

  it("can be closed before the code is confirmed, changing nothing", async () => {
    mockStatus(OFF);
    let enabled = false;
    server.use(
      http.post("/auth/two-step/setup", () => HttpResponse.json({ secret: "JBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/x" })),
      http.post("/auth/two-step/enable", () => {
        enabled = true;
        return HttpResponse.json({ recovery_codes: CODES });
      }),
    );
    const { user } = await renderSection();
    await user.click(screen.getByRole("button", { name: "Set up" }));
    const first = await screen.findByRole("dialog", { name: "Set up two-step sign-in" });
    await user.type(within(first).getByLabelText("Current password"), PASSWORD);
    await user.click(within(first).getByRole("button", { name: "Continue" }));
    const scan = await screen.findByRole("dialog", { name: "Scan this with your authenticator app" });
    await user.click(within(scan).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(enabled).toBe(false);

    // Opening it again starts from the password.
    await user.click(screen.getByRole("button", { name: "Set up" }));
    expect(await screen.findByRole("dialog", { name: "Set up two-step sign-in" })).toBeInTheDocument();
  });

  it("shows when it's on and how many recovery codes are left, warning when few are", async () => {
    mockStatus({ ...ON, recovery_codes_remaining: 2 });
    await renderSection();
    expect(screen.getByText("On since 20 Oct 2026.")).toBeInTheDocument();
    expect(screen.getByText("2 recovery codes left.")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Two-step sign-in" })).getByRole("status")).toHaveTextContent(
      "You have only 2 recovery codes left. Make new codes so you can still sign in if you lose your phone.",
    );
    expect(screen.getByRole("button", { name: "New recovery codes" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Turn off" })).toBeEnabled();
  });

  it("doesn't warn with plenty of recovery codes", async () => {
    mockStatus(ON);
    await renderSection();
    expect(screen.getByText("8 recovery codes left.")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Two-step sign-in" })).queryByRole("status")).not.toBeInTheDocument();
  });

  it("can't be turned off when the sign-in policy requires it, and says why", async () => {
    mockStatus({ ...ON, required: true });
    await renderSection();
    const turnOff = screen.getByRole("button", { name: "Turn off" });
    expect(turnOff).toBeDisabled();
    expect(turnOff).toHaveAccessibleDescription("Required for your role by the sign-in policy.");
    expect(screen.getByRole("button", { name: "New recovery codes" })).toBeEnabled();
  });

  it("turns off with the password and a recovery code", async () => {
    const status = mockStatus(ON);
    let body: unknown;
    server.use(
      http.post("/auth/two-step/disable", async ({ request }) => {
        body = await request.json();
        status.current = OFF;
        return HttpResponse.json(OFF);
      }),
    );
    const { user } = await renderSection();
    await user.click(screen.getByRole("button", { name: "Turn off" }));
    const dialog = await screen.findByRole("dialog", { name: "Turn off two-step sign-in?" });
    await user.type(within(dialog).getByLabelText("Current password"), PASSWORD);
    expect(within(dialog).getByLabelText("Code from your authenticator app")).toHaveAttribute("inputmode", "numeric");
    await user.click(within(dialog).getByRole("button", { name: "Use a recovery code instead" }));
    const code = within(dialog).getByLabelText("Recovery code");
    expect(code).toHaveAttribute("inputmode", "text");
    expect(code).toHaveFocus();
    await user.type(code, " ABCDE-23456 ");
    await user.click(within(dialog).getByRole("button", { name: "Turn off" }));

    expect(await screen.findByText("Two-step sign-in is off. Other devices have been signed out.")).toBeInTheDocument();
    expect(body).toEqual({ current_password: PASSWORD, code: "ABCDE-23456", method: "recovery_code" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Set up" })).toBeInTheDocument();
  });

  it("puts a wrong password and a wrong code on their own fields, and a policy refusal in the banner", async () => {
    mockStatus(ON);
    const answers = [
      fieldError("current_password", "Your current password is incorrect"),
      fieldError("code", "That code isn't right."),
      HttpResponse.json({ detail: "Two-step sign-in is required for your role, so it can't be turned off." }, { status: 403 }),
    ];
    server.use(http.post("/auth/two-step/disable", () => answers.shift()));
    const { user } = await renderSection();
    await user.click(screen.getByRole("button", { name: "Turn off" }));
    const dialog = await screen.findByRole("dialog", { name: "Turn off two-step sign-in?" });
    const password = within(dialog).getByLabelText("Current password");
    const code = within(dialog).getByLabelText("Code from your authenticator app");
    await user.type(password, PASSWORD);
    await user.type(code, "123456");
    const submit = within(dialog).getByRole("button", { name: "Turn off" });

    await user.click(submit);
    expect(await within(dialog).findByText("Your current password is incorrect")).toBeInTheDocument();
    expect(password).toHaveAttribute("aria-invalid", "true");
    expect(password).toHaveFocus();
    expect(within(dialog).queryByText("Please fix the highlighted fields.")).not.toBeInTheDocument();

    await user.click(submit);
    expect(await within(dialog).findByText("That code isn't right.")).toBeInTheDocument();
    expect(code).toHaveAttribute("aria-invalid", "true");
    expect(code).toHaveFocus();

    await user.click(submit);
    expect(await within(dialog).findByText("Two-step sign-in is required for your role, so it can't be turned off.")).toBeInTheDocument();
    expect(screen.getAllByRole("alert").some((el) => el.textContent?.includes("required for your role"))).toBe(true);
  });

  it("makes new recovery codes and shows them once", async () => {
    const status = mockStatus({ ...ON, recovery_codes_remaining: 1 });
    let body: unknown;
    server.use(
      http.post("/auth/two-step/recovery-codes", async ({ request }) => {
        body = await request.json();
        status.current = { ...ON, recovery_codes_remaining: 10 };
        return HttpResponse.json({ recovery_codes: CODES });
      }),
    );
    const { user } = await renderSection();
    await user.click(screen.getByRole("button", { name: "New recovery codes" }));
    const dialog = await screen.findByRole("dialog", { name: "Make new recovery codes" });
    await user.type(within(dialog).getByLabelText("Current password"), PASSWORD);
    await user.type(within(dialog).getByLabelText("Code from your authenticator app"), "123456");
    await user.click(within(dialog).getByRole("button", { name: "Make new codes" }));

    const codes = await screen.findByRole("dialog", { name: "Save your new recovery codes" });
    await waitFor(() => expect(within(codes).getByRole("list", { name: "Recovery codes" })).toHaveFocus());
    expect(body).toEqual({ current_password: PASSWORD, code: "123456", method: "totp" });
    expect(within(codes).getByText(CODES[0]!)).toBeInTheDocument();
    await user.click(within(codes).getByRole("checkbox", { name: "I've saved these codes somewhere safe" }));
    await user.click(within(codes).getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(await screen.findByText("10 recovery codes left.")).toBeInTheDocument();
  });
});
