import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { SecurityPolicy, SmtpTestResult, SystemEmailSettings, SystemStatus } from "./api";
import { SystemPage } from "./SystemPage";

const STATUS: SystemStatus = {
  version: "0.2.0",
  environment: "development",
  live_model: "gemini-3.8-live",
  summary_model: "gemini-3.5-flash",
  checks: [
    { name: "database", label: "Database", status: "ok", detail: "Responding; 1.2 MB on disk" },
    { name: "telephony", label: "Telephony service", status: "error", detail: "Not reachable on 127.0.0.1:4573" },
    { name: "failed_ingest", label: "Unsaved call records", status: "warning", detail: "2 call records waiting" },
  ],
};

const DEFAULT_EMAIL_SETTINGS: SystemEmailSettings = {
  smtp_host: "smtp.example.com",
  smtp_port: 587,
  smtp_username: "mailer",
  smtp_from_email: "no-reply@example.com",
  smtp_use_tls: true,
  has_smtp_password: true,
};

function mockSystem(
  policy: SecurityPolicy = { lockout_threshold: 10, lockout_minutes: 15, password_min_length: 12, password_require_mix: true, access_minutes: 15, session_days: 7 },
  emailSettings: SystemEmailSettings = DEFAULT_EMAIL_SETTINGS,
) {
  const puts: unknown[] = [];
  const emailPuts: unknown[] = [];
  server.use(
    http.get("/api/system/status", () => HttpResponse.json(STATUS)),
    http.get("/api/system/security-policy", () => HttpResponse.json(policy)),
    http.put("/api/system/security-policy", async ({ request }) => {
      const body = await request.json();
      puts.push(body);
      return HttpResponse.json(body);
    }),
    http.get("/api/system/email-settings", () => HttpResponse.json(emailSettings)),
    http.put("/api/system/email-settings", async ({ request }) => {
      const body = await request.json();
      emailPuts.push(body);
      return HttpResponse.json({ ...emailSettings, ...(body as object), has_smtp_password: true });
    }),
    http.post("/api/system/test-smtp", () =>
      HttpResponse.json<SmtpTestResult>({ ok: true, detail: "Test email sent to super_admin@example.com" }),
    ),
    http.post("/api/system/checks/gemini", () =>
      HttpResponse.json({
        checks: [{ name: "gemini_live_model", label: "Live voice model", status: "ok", detail: "gemini-3.8-live is available" }],
      }),
    ),
  );
  return { puts, emailPuts };
}

const superMe = makeMe("super_admin", { tenant_id: null, tenant_name: null });

describe("SystemPage", () => {
  it("shows version, models and each health check with its real status", async () => {
    mockSystem();
    renderPage(<SystemPage />, { path: "/system", me: superMe });
    const checks = await screen.findByRole("list", { name: "Health checks" });
    expect(screen.getByText("0.2.0")).toBeInTheDocument();
    expect(screen.getByText("gemini-3.8-live")).toBeInTheDocument();
    expect(within(checks).getByText("Database").closest("li")).toHaveTextContent("OK");
    expect(within(checks).getByText("Telephony service").closest("li")).toHaveTextContent("Problem");
    expect(within(checks).getByText("Unsaved call records").closest("li")).toHaveTextContent("Needs attention");
  });

  it("runs an outside-service check only when asked", async () => {
    mockSystem();
    const { user } = renderPage(<SystemPage />, { path: "/system", me: superMe });
    await screen.findByRole("list", { name: "Health checks" });
    expect(screen.getAllByText("Not checked yet.")).toHaveLength(2);
    await user.click(screen.getByRole("button", { name: "Check Gemini models" }));
    expect(await screen.findByText("gemini-3.8-live is available")).toBeInTheDocument();
  });

  it("saves the sign-in security policy as numbers", async () => {
    const { puts } = mockSystem();
    const { user } = renderPage(<SystemPage />, { path: "/system", me: superMe });
    const threshold = await screen.findByLabelText("Wrong passwords before locking");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.clear(threshold);
    await user.type(threshold, "5");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Sign-in security saved. It applies from the next sign-in attempt.")).toBeInTheDocument();
    expect(puts).toEqual([{ lockout_threshold: 5, lockout_minutes: 15, password_min_length: 12, password_require_mix: true, access_minutes: 15, session_days: 7 }]);
  });

  it("rejects an out-of-range value without saving", async () => {
    const { puts } = mockSystem();
    const { user } = renderPage(<SystemPage />, { path: "/system", me: superMe });
    const threshold = await screen.findByLabelText("Wrong passwords before locking");
    await user.clear(threshold);
    await user.type(threshold, "1");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Use a number from 3 to 50.")).toBeInTheDocument();
    expect(puts).toEqual([]);
  });

  it("shows the email server, with no recipient of its own", async () => {
    mockSystem();
    renderPage(<SystemPage />, { path: "/system", me: superMe });
    expect(await screen.findByLabelText("SMTP host / server")).toHaveValue("smtp.example.com");
    expect(screen.getByRole("heading", { name: "Email server" })).toBeInTheDocument();
    // Recipients are chosen per organisation, in Reception settings.
    expect(screen.queryByLabelText(/recipient/i)).not.toBeInTheDocument();
  });

  it("saves the email server, keeping the saved password when the field is left blank", async () => {
    const { emailPuts } = mockSystem();
    const { user } = renderPage(<SystemPage />, { path: "/system", me: superMe });
    const host = await screen.findByLabelText("SMTP host / server");
    await user.clear(host);
    await user.type(host, "mail.acme.example.com");
    await user.click(screen.getByRole("button", { name: "Save email settings" }));

    expect(await screen.findByText("Email server saved.")).toBeInTheDocument();
    expect(emailPuts).toEqual([
      {
        smtp_host: "mail.acme.example.com",
        smtp_port: 587,
        smtp_username: "mailer",
        smtp_from_email: "no-reply@example.com",
        smtp_use_tls: true,
      },
    ]);
  });

  it("sends the test email to the super admin who asked, once changes are saved", async () => {
    mockSystem();
    const { user } = renderPage(<SystemPage />, { path: "/system", me: superMe });
    const send = await screen.findByRole("button", { name: "Send a test email" });
    expect(send).toHaveAccessibleDescription("Goes to you, super_admin@example.com.");

    await user.type(screen.getByLabelText("SMTP host / server"), "x");
    expect(send).toBeDisabled();
    await user.click(within(send.closest("form")!).getByRole("button", { name: "Cancel" }));

    await user.click(send);
    expect(await screen.findByRole("status", { name: "" })).toHaveTextContent("Test email sent to super_admin@example.com");
  });
});
