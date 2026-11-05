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
  policy: SecurityPolicy = { lockout_threshold: 10, lockout_minutes: 15, password_min_length: 12, password_require_mix: true, access_minutes: 15, session_days: 7, require_two_step_for_admins: false },
  emailSettings: SystemEmailSettings = DEFAULT_EMAIL_SETTINGS,
) {
  const puts: unknown[] = [];
  const emailPuts: unknown[] = [];
  server.use(
    http.get("/api/system/status", () => HttpResponse.json(STATUS)),
    // The page's Alerts, Backups and Updates sections (their own tests cover them).
    http.get("/api/system/updates", () =>
      HttpResponse.json({ available: false, installed: "1.4.0", check: null, latest: null, notes: [], scheduled: null, preparing: null, run: null, log: [], live_calls: 0, backups: false }),
    ),
    http.get("/api/system/incidents", () => HttpResponse.json({ open: [], recent: [] })),
    http.get("/api/system/backups", () =>
      HttpResponse.json({ configured: false, last: null, next_run_at: null, keep: 14, copies: 0 }),
    ),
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

  it("puts outage alerts after the health checks, then backups", async () => {
    mockSystem();
    renderPage(<SystemPage />, { path: "/system", me: superMe });
    const health = await screen.findByRole("region", { name: "Health checks" });
    const alerts = screen.getByRole("region", { name: "Outage alerts" });
    const backups = screen.getByRole("region", { name: "Backups" });
    expect(health.compareDocumentPosition(alerts) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(alerts.compareDocumentPosition(backups) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("runs an outside-service check only when asked", async () => {
    mockSystem();
    const { user } = renderPage(<SystemPage />, { path: "/system", me: superMe });
    await screen.findByRole("list", { name: "Health checks" });
    expect(screen.getAllByText("Not checked yet.")).toHaveLength(2);
    await user.click(screen.getByRole("button", { name: "Check Gemini models" }));
    expect(await screen.findByText("gemini-3.8-live is available")).toBeInTheDocument();
  });
});
