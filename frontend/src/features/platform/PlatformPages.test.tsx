import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { AiModelsPage } from "./AiModelsPage";
import { EmailServerPage } from "./EmailServerPage";
import { SecurityPage } from "./SecurityPage";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { SecurityPolicy, SmtpTestResult, SystemEmailSettings, SystemStatus } from "@/features/system/api";

const STATUS: SystemStatus = {
  version: "0.2.0",
  environment: "development",
  live_model: "gemini-3.8-live",
  summary_model: "gemini-3.5-flash",
  server_id: "srv_0123456789abcdef01234567",
  edition: "Self-hosted",
  reenter: [],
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
  encrypted: true,
};

function mockSystem(
  policy: SecurityPolicy = { lockout_threshold: 10, lockout_minutes: 15, password_min_length: 12, password_require_mix: true, access_minutes: 15, session_days: 7, require_two_step_for_admins: false },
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

describe("Sign-in security", () => {
  it("saves the whole policy, lockout to session length, as numbers", async () => {
    const { puts } = mockSystem();
    const { user } = renderPage(<SecurityPage />, { path: "/settings/security", me: superMe });
    const threshold = await screen.findByLabelText("Lock an account after");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.clear(threshold);
    await user.type(threshold, "5");
    await user.clear(screen.getByLabelText("Keep a device signed in for"));
    await user.type(screen.getByLabelText("Keep a device signed in for"), "30");
    await user.click(screen.getByRole("checkbox", { name: "Require upper and lower case, a digit and a symbol" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Sign-in security saved.")).toBeInTheDocument();
    expect(puts).toEqual([
      {
        lockout_threshold: 5,
        lockout_minutes: 15,
        password_min_length: 12,
        password_require_mix: false,
        require_two_step_for_admins: false,
        access_minutes: 15,
        session_days: 30,
      },
    ]);
  });

  it("requires two-step sign-in for admins when ticked", async () => {
    const { puts } = mockSystem();
    const { user } = renderPage(<SecurityPage />, { path: "/settings/security", me: superMe });
    const section = await screen.findByRole("region", { name: "Two-step sign-in" });
    const box = within(section).getByRole("checkbox", { name: "Require two-step sign-in for admins and super admins" });
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(/authenticator app after their password/);

    await user.click(box);
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Sign-in security saved.")).toBeInTheDocument();
    expect(puts).toEqual([expect.objectContaining({ require_two_step_for_admins: true, password_require_mix: true })]);
    expect(box).toBeChecked();
  });

  it("explains a refusal to require two-step before you have it yourself", async () => {
    mockSystem();
    const refusal = "Turn on two-step sign-in for your own account (My account) before requiring it.";
    server.use(http.put("/api/system/security-policy", () => HttpResponse.json({ detail: refusal }, { status: 409 })));
    const { user } = renderPage(<SecurityPage />, { path: "/settings/security", me: superMe });
    await user.click(
      await screen.findByRole("checkbox", { name: "Require two-step sign-in for admins and super admins" }),
    );
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(refusal);
    expect(screen.queryByText("Sign-in security saved.")).not.toBeInTheDocument();
    // The change stays on screen to fix or cancel.
    expect(screen.getByRole("checkbox", { name: "Require two-step sign-in for admins and super admins" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("refuses an out-of-range value without saving", async () => {
    const { puts } = mockSystem();
    const { user } = renderPage(<SecurityPage />, { path: "/settings/security", me: superMe });
    const length = await screen.findByLabelText("At least");
    await user.clear(length);
    await user.type(length, "6");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Use a whole number from 8 to 64.")).toBeInTheDocument();
    expect(puts).toEqual([]);
  });
});

describe("Email server", () => {
  it("shows the email server, with no recipient of its own", async () => {
    mockSystem();
    renderPage(<EmailServerPage />, { path: "/settings/email", me: superMe });
    expect(await screen.findByLabelText("SMTP host / server")).toHaveValue("smtp.example.com");
    expect(screen.getByRole("heading", { name: "Email server" })).toBeInTheDocument();
    // Recipients are chosen per organisation, in Reception settings.
    expect(screen.queryByLabelText(/recipient/i)).not.toBeInTheDocument();
  });

  it("warns, in plain words, when mail is sent without encryption", async () => {
    mockSystem(undefined, { ...DEFAULT_EMAIL_SETTINGS, smtp_use_tls: false, encrypted: false });
    renderPage(<EmailServerPage />, { path: "/settings/email", me: superMe });
    const warning = await screen.findByRole("alert");
    expect(warning).toHaveTextContent(
      "Mail is sent without encryption. Call summaries still go out; scheduled reports won't be sent until TLS is on.",
    );
  });

  it("says nothing about encryption when mail is encrypted, or no server is set", async () => {
    mockSystem();
    const first = renderPage(<EmailServerPage />, { path: "/settings/email", me: superMe });
    await screen.findByLabelText("SMTP host / server");
    expect(screen.queryByText(/without encryption/)).not.toBeInTheDocument();
    first.unmount();

    mockSystem(undefined, { ...DEFAULT_EMAIL_SETTINGS, smtp_host: null, encrypted: false });
    renderPage(<EmailServerPage />, { path: "/settings/email", me: superMe });
    await screen.findByLabelText("SMTP host / server");
    expect(screen.queryByText(/without encryption/)).not.toBeInTheDocument();
  });

  it("saves the email server, keeping the saved password when the field is left blank", async () => {
    const { emailPuts } = mockSystem();
    const { user } = renderPage(<EmailServerPage />, { path: "/settings/email", me: superMe });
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
    const { user } = renderPage(<EmailServerPage />, { path: "/settings/email", me: superMe });
    const send = await screen.findByRole("button", { name: "Send a test email" });
    expect(send).toHaveAccessibleDescription("Goes to you, super_admin@example.com.");

    await user.type(screen.getByLabelText("SMTP host / server"), "x");
    expect(send).toBeDisabled();
    await user.click(within(send.closest("form")!).getByRole("button", { name: "Cancel" }));

    await user.click(send);
    expect(await screen.findByRole("status", { name: "" })).toHaveTextContent("Test email sent to super_admin@example.com");
  });
});

describe("AI models", () => {
  const noHelpKey = { configured: false, source: null, last4: null };
  beforeEach(() => {
    server.use(
      http.get("/api/system/gemini-key", () => HttpResponse.json({ configured: true, source: "server", last4: "abcd" })),
      http.get("/api/system/help-key", () => HttpResponse.json(noHelpKey)),
    );
  });

  it("gives Ask for help its own key, and removes it", async () => {
    const saved: unknown[] = [];
    server.use(
      http.get("/api/system/ai-models", () =>
        HttpResponse.json({ live_model: "gemini-3.8-live", summary_model: "gemini-3.5-flash", summary_fallback_model: null }),
      ),
      http.put("/api/system/help-key", async ({ request }) => {
        saved.push(await request.json());
        return HttpResponse.json({ configured: true, source: "dashboard", last4: "HELP" });
      }),
      http.delete("/api/system/help-key", () => HttpResponse.json(noHelpKey)),
    );
    const { user } = renderPage(<AiModelsPage />, { path: "/settings/ai-models", me: superMe });
    expect(await screen.findByText("Not set: Ask for help uses the API key above.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove help key" })).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Help key"), "AIzaSyD-help-key_0123456789abcdefHELP");
    await user.click(screen.getByRole("button", { name: "Save help key" }));
    expect(await screen.findByText("HELP")).toBeInTheDocument();
    expect(saved).toEqual([{ api_key: "AIzaSyD-help-key_0123456789abcdefHELP" }]);
    expect(screen.getByLabelText("New help key")).toHaveValue("");

    await user.click(screen.getByRole("button", { name: "Remove help key" }));
    expect(await screen.findByText("Not set: Ask for help uses the API key above.")).toBeInTheDocument();
  });

  it("shows which key is in use, never the key, and saves a new one", async () => {
    const saved: unknown[] = [];
    server.use(
      http.get("/api/system/ai-models", () =>
        HttpResponse.json({ live_model: "gemini-3.8-live", summary_model: "gemini-3.5-flash", summary_fallback_model: null }),
      ),
      http.put("/api/system/gemini-key", async ({ request }) => {
        saved.push(await request.json());
        return HttpResponse.json({ configured: true, source: "dashboard", last4: "WXYZ" });
      }),
    );
    const { user } = renderPage(<AiModelsPage />, { path: "/settings/ai-models", me: superMe });
    expect(await screen.findByText(/From the server's \.env file/)).toBeInTheDocument();
    expect(screen.getByText("abcd")).toBeInTheDocument();

    await user.type(screen.getByLabelText("New key"), "AIzaSyD-new-key_0123456789abcdefWXYZ");
    await user.click(screen.getByRole("button", { name: "Save key" }));
    expect(await screen.findByText("Gemini key saved. The next call uses it.")).toBeInTheDocument();
    expect(saved).toEqual([{ api_key: "AIzaSyD-new-key_0123456789abcdefWXYZ" }]);
    expect(await screen.findByText("WXYZ")).toBeInTheDocument();
    expect(screen.getByLabelText("New key")).toHaveValue("");
  });

  it("says when there is no key yet", async () => {
    server.use(
      http.get("/api/system/gemini-key", () => HttpResponse.json({ configured: false, source: null, last4: null })),
      http.get("/api/system/ai-models", () =>
        HttpResponse.json({ live_model: "gemini-3.8-live", summary_model: "gemini-3.5-flash", summary_fallback_model: null }),
      ),
    );
    renderPage(<AiModelsPage />, { path: "/settings/ai-models", me: superMe });
    expect(await screen.findByText(/No key yet/)).toBeInTheDocument();
    expect(screen.getByLabelText("Key")).toBeInTheDocument();
  });

  it("changes the models every call uses, and checks them on request", async () => {
    const saved: unknown[] = [];
    server.use(
      http.get("/api/system/ai-models", () =>
        HttpResponse.json({ live_model: "gemini-3.8-live", summary_model: "gemini-3.5-flash", summary_fallback_model: null }),
      ),
      http.put("/api/system/ai-models", async ({ request }) => {
        const body = await request.json();
        saved.push(body);
        return HttpResponse.json(body);
      }),
      http.post("/api/system/checks/gemini", () =>
        HttpResponse.json({ checks: [{ name: "gemini_live_model", label: "Voice model", status: "ok", detail: "gemini-3.9-live is available" }] }),
      ),
    );
    const { user } = renderPage(<AiModelsPage />, { path: "/settings/ai-models", me: superMe });
    const live = await screen.findByLabelText("Voice model");
    await user.clear(live);
    await user.type(live, "gemini-3.9-live");
    expect(screen.getByRole("button", { name: "Check these models" })).toBeDisabled(); // save first
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("AI models saved. The next call uses them.")).toBeInTheDocument();
    expect(saved).toEqual([{ live_model: "gemini-3.9-live", summary_model: "gemini-3.5-flash", summary_fallback_model: null }]);
    await user.click(screen.getByRole("button", { name: "Check these models" }));
    expect(await screen.findByText("gemini-3.9-live is available")).toBeInTheDocument();
  });

  it("refuses a model name Google wouldn't use", async () => {
    server.use(
      http.get("/api/system/ai-models", () =>
        HttpResponse.json({ live_model: "gemini-3.8-live", summary_model: "gemini-3.5-flash", summary_fallback_model: null }),
      ),
    );
    const { user } = renderPage(<AiModelsPage />, { path: "/settings/ai-models", me: superMe });
    const live = await screen.findByLabelText("Voice model");
    await user.clear(live);
    await user.type(live, "Gemini Live!");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Use Google's model id: lowercase letters, digits, dots and hyphens.")).toBeInTheDocument();
  });
});
