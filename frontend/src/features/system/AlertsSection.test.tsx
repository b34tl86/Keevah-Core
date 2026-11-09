import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, renderPage } from "@/test/render";
import type { BackupStatus, Incident, Incidents } from "@/types/api";
import { AlertsSection } from "./AlertsSection";
import type { HealthCheck, SystemStatus } from "./api";
import { SystemPage } from "./SystemPage";

const superMe = makeMe("super_admin", { tenant_id: null, tenant_name: null });

const incident = (overrides: Partial<Incident>): Incident => ({
  id: 1,
  key: "telephony",
  tenant_id: null,
  tenant_name: null,
  title: "Telephony service isn't answering",
  detail: "",
  opened_at: "2026-10-26T08:00:00",
  closed_at: null,
  ...overrides,
});

const LINE_DOWN = incident({
  id: 9,
  key: "line:7",
  tenant_id: 7,
  tenant_name: "Acme Corp",
  title: "Phone line down for Acme Corp",
  detail: "acme-pbx is Unreachable",
  opened_at: "2026-10-26T08:15:00",
});

const INCIDENTS: Incidents = {
  open: [LINE_DOWN],
  recent: [
    incident({
      id: 8,
      detail: "Not reachable on 127.0.0.1:4573; calls go to the fallback",
      opened_at: "2026-10-25T21:00:00",
      closed_at: "2026-10-25T21:12:00",
    }),
    incident({
      id: 5,
      key: "line:4",
      tenant_id: 4,
      tenant_name: "Beta Trading",
      title: "Phone line down for Beta Trading",
      detail: "No longer watched: the organisation was deactivated.",
      opened_at: "2026-10-20T10:00:00",
      closed_at: "2026-10-20T13:30:00",
    }),
  ],
};

const ALERTS_OK: HealthCheck = { name: "alerts", label: "Outage alerts", status: "ok", detail: "Emailed to 2 super admins" };
const NO_EMAIL_SERVER: HealthCheck = {
  name: "alerts",
  label: "Outage alerts",
  status: "warning",
  detail: "Alerts can't be delivered: no email server",
};

const status = (checks: HealthCheck[]): SystemStatus => ({
  version: "0.2.0",
  environment: "production",
  live_model: "gemini-3.8-live",
  summary_model: "gemini-3.5-flash",
  server_id: "srv_0123456789abcdef01234567",
  edition: "Self-hosted",
  reenter: [],
  checks: [{ name: "database", label: "Database", status: "ok", detail: "Responding; 1.2 MB on disk" }, ...checks],
});

/** The incidents and the status checks; POST /alerts/test answers each of `tests` in turn. Returns what was asked. */
function mockAlerts({
  incidents = INCIDENTS,
  checks = [ALERTS_OK],
  tests = [() => HttpResponse.json({ sent: 2 }, { status: 202 })],
}: { incidents?: Incidents; checks?: HealthCheck[]; tests?: Array<() => Response> } = {}) {
  const asked: URLSearchParams[] = [];
  const posts: number[] = [];
  server.use(
    http.get("/api/system/incidents", ({ request }) => {
      asked.push(new URL(request.url).searchParams);
      return HttpResponse.json(incidents);
    }),
    http.get("/api/system/status", () => HttpResponse.json(status(checks))),
    http.post("/api/system/alerts/test", () => {
      posts.push(posts.length);
      return tests[Math.min(posts.length, tests.length) - 1]!();
    }),
  );
  return { asked, posts };
}

async function alertsSection() {
  return screen.findByRole("region", { name: "Outage alerts" });
}

describe("AlertsSection", () => {
  it("alerts lists open incidents first, then the last 30 days", async () => {
    const { asked } = mockAlerts();
    renderPage(<AlertsSection />, { path: "/system", me: superMe });
    const section = await alertsSection();
    const open = await within(section).findByRole("list", { name: "Open now" });
    const recent = within(section).getByRole("list", { name: "Last 30 days" });
    expect(open.compareDocumentPosition(recent) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(asked[0]?.get("days")).toBe("30");

    const [down] = within(open).getAllByRole("listitem");
    expect(down).toHaveTextContent("Phone line down for Acme Corp");
    expect(down).toHaveTextContent("Down");
    expect(down).toHaveTextContent("acme-pbx is Unreachable");
    expect(down).toHaveTextContent("Since 26 Oct 2026, 08:15 UTC");

    const [resolved, unwatched] = within(recent).getAllByRole("listitem");
    expect(resolved).toHaveTextContent("Telephony service isn't answering");
    expect(resolved).toHaveTextContent("Resolved");
    expect(resolved).toHaveTextContent("25 Oct 2026, 21:00 UTC · lasted 12 min");
    expect(unwatched).toHaveTextContent("Phone line down for Beta Trading");
    expect(unwatched).toHaveTextContent("No longer watched");
    // The reason once, without the prefix the state word already says.
    expect(within(unwatched!).getByText("The organisation was deactivated.")).toBeInTheDocument();
    expect(unwatched).not.toHaveTextContent("No longer watched: ");
  });

  it("says plainly when nothing is down and nothing happened in 30 days", async () => {
    mockAlerts({ incidents: { open: [], recent: [] } });
    renderPage(<AlertsSection />, { path: "/system", me: superMe });
    const section = await alertsSection();
    expect(await within(section).findByText("Nothing is down right now.")).toBeInTheDocument();
    expect(within(section).getByText("No problems in the last 30 days.")).toBeInTheDocument();
  });

  it("Send test alert posts and announces how many were sent", async () => {
    const { posts } = mockAlerts({
      tests: [
        () => HttpResponse.json({ sent: 2 }, { status: 202 }),
        () => HttpResponse.json({ sent: 1 }, { status: 202 }),
      ],
    });
    const { user } = renderPage(<AlertsSection />, { path: "/system", me: superMe });
    const section = await alertsSection();
    const button = await within(section).findByRole("button", { name: "Send test alert" });
    const announced = within(section).getByRole("status");
    expect(announced).toBeEmptyDOMElement();

    await user.click(button);
    expect(await within(announced).findByText("Test alert emailed to 2 super admins.")).toBeInTheDocument();
    expect(posts).toHaveLength(1);

    await user.click(button);
    expect(await within(announced).findByText("Test alert emailed to 1 super admin.")).toBeInTheDocument();
    expect(posts).toHaveLength(2);
  });

  it("a second press while one is sending sends nothing more, and focus stays on the button", async () => {
    let release = () => {};
    const answered = new Promise<void>((resolve) => (release = resolve));
    mockAlerts();
    const posts: number[] = [];
    server.use(
      // Answered only when the test says so, so the second press lands while the first is sending.
      http.post("/api/system/alerts/test", async () => {
        posts.push(posts.length);
        await answered;
        return HttpResponse.json({ sent: 2 }, { status: 202 });
      }),
    );
    const { user } = renderPage(<AlertsSection />, { path: "/system", me: superMe });
    const section = await alertsSection();
    const button = await within(section).findByRole("button", { name: "Send test alert" });

    await user.click(button);
    expect(button).toHaveAttribute("aria-disabled", "true");
    await user.click(button);
    expect(button).toHaveFocus();
    release();
    expect(await within(section).findByText("Test alert emailed to 2 super admins.")).toBeInTheDocument();
    expect(posts).toHaveLength(1);
  });

  it("a test alert that reached nobody, or one too many, is explained", async () => {
    mockAlerts({
      tests: [
        () => HttpResponse.json({ sent: 0 }, { status: 202 }),
        () => HttpResponse.json({ detail: "Rate limit exceeded. Try again later." }, { status: 429 }),
      ],
    });
    const { user } = renderPage(<AlertsSection />, { path: "/system", me: superMe });
    const section = await alertsSection();
    const button = await within(section).findByRole("button", { name: "Send test alert" });

    await user.click(button);
    expect(await within(section).findByRole("status")).toHaveTextContent(
      "The test alert wasn't sent to anyone. Check the email server, and that a super admin is active.",
    );

    await user.click(button);
    expect(await within(section).findByRole("alert")).toHaveTextContent("Too many test alerts. Wait a minute and try again.");
    // The old result is gone, so it can't be read as this press's.
    expect(within(section).getByRole("status")).toBeEmptyDOMElement();
  });

  it('"Alerts can\'t be delivered" row shown when no email server', async () => {
    mockAlerts({ checks: [NO_EMAIL_SERVER] });
    const backups: BackupStatus = { configured: false, last: null, next_run_at: null, keep: 14, copies: 0 };
    server.use(
      http.get("/api/system/backups", () => HttpResponse.json(backups)),
      http.get("/api/system/updates", () => new HttpResponse(null, { status: 404 })), // its own tests cover it
    );
    renderPage(<SystemPage />, { path: "/system", me: superMe });

    // In the health checks, as any check...
    const checks = await screen.findByRole("list", { name: "Checks that need a look" });
    expect(within(checks).getByText("Outage alerts").closest("li")).toHaveTextContent(
      "Alerts can't be delivered: no email server",
    );
    expect(within(checks).getByText("Outage alerts").closest("li")).toHaveTextContent("Needs attention");

    // ...and beside Send test alert, with where to fix it.
    const section = await alertsSection();
    expect(await within(section).findByText("Alerts can't be delivered: no email server")).toBeInTheDocument();
    expect(within(section).getByRole("link", { name: "Email server settings" })).toHaveAttribute("href", "/settings/email");
  });

  it("names who alerts reach when they can be delivered", async () => {
    mockAlerts();
    renderPage(<AlertsSection />, { path: "/system", me: superMe });
    const section = await alertsSection();
    expect(await within(section).findByText("Emailed to 2 super admins")).toBeInTheDocument();
    expect(within(section).queryByRole("link", { name: "Email server settings" })).not.toBeInTheDocument();
  });
});
