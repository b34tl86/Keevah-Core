import { screen, waitFor, within } from "@testing-library/react";
import { resetWidth, setWidth } from "@/test/width";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { server } from "@/test/msw";
import { makeMe, makeTenant, renderPage } from "@/test/render";
import type { AuditEvent, AuditPage } from "./api";
import { AuditLogPage } from "./AuditLogPage";

function event(overrides: Partial<AuditEvent>): AuditEvent {
  return {
    id: 1,
    created_at: "2026-10-23T09:15:00",
    action: "auth.login",
    outcome: "success",
    actor_id: 7,
    actor_email: "ada@acme.test",
    tenant_id: 1,
    subject: "ada@acme.test",
    target_type: null,
    target_id: null,
    ip: "203.0.113.9",
    details: {},
    ...overrides,
  };
}

const EVENTS: AuditEvent[] = [
  event({ id: 3, action: "auth.login_failed", outcome: "failure", actor_id: null, actor_email: null,
    subject: "mallory@acme.test", details: { reason: "wrong_password" } }),
  event({ id: 2, action: "user.updated", details: { email: "vic@acme.test", changes: { role: ["viewer", "admin"] } } }),
  event({ id: 1, action: "call_logs.exported", details: { rows: 12, filters: { caller_name: "John" } } }),
];

function mockEvents(items: AuditEvent[] = EVENTS, seen: URLSearchParams[] = []) {
  server.use(
    http.get("/api/audit-events", ({ request }) => {
      seen.push(new URL(request.url).searchParams);
      const page: AuditPage = { items, total: items.length, page: 1, page_size: 50 };
      return HttpResponse.json(page);
    }),
    http.get("/api/tenants", () => HttpResponse.json([makeTenant({ id: 1, name: "Acme Corp" })])),
  );
  return seen;
}

describe("AuditLogPage", () => {
  it("describes each event in plain language with its outcome", async () => {
    mockEvents();
    renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("admin") });
    const table = await screen.findByRole("table", { name: "Audit log" });

    const failed = within(table).getByRole("row", { name: /Sign-in failed/ });
    expect(within(failed).getByText("Wrong password")).toBeInTheDocument();
    expect(within(failed).getByText("mallory@acme.test")).toBeInTheDocument();
    expect(within(failed).getByText("Failed")).toBeInTheDocument();

    const changed = within(table).getByRole("row", { name: /Changed a user/ });
    expect(within(changed).getByText("Role: viewer → admin")).toBeInTheDocument();
    expect(within(table).getByText("12 rows, filtered by caller name")).toBeInTheDocument();

    expect(screen.getByText(/in Acme Corp\. Entries can't be edited or deleted\./)).toBeInTheDocument();
    expect(within(table).queryByRole("columnheader", { name: "Organisation" })).not.toBeInTheDocument();
  });

  it("shows the organisation column to super admins", async () => {
    mockEvents();
    renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("super_admin", { tenant_id: null, tenant_name: null }) });
    const table = await screen.findByRole("table", { name: "Audit log" });
    expect(within(table).getByRole("columnheader", { name: "Organisation" })).toBeInTheDocument();
    await waitFor(() => expect(within(table).getAllByText("Acme Corp").length).toBeGreaterThan(0));
  });

  it("sends the type filter to the server and starts from page 1", async () => {
    const seen = mockEvents();
    const { user } = renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("admin") });
    await screen.findByRole("table", { name: "Audit log" });
    await user.click(screen.getByRole("combobox", { name: "Filter by type" }));
    await user.click(await screen.findByRole("option", { name: "Sign-ins" }));
    await waitFor(() => expect(seen.at(-1)?.get("category")).toBe("signins"));
    expect(seen.at(-1)?.get("page")).toBe("1");
  });

  it("explains an empty log", async () => {
    mockEvents([]);
    renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("admin") });
    expect(await screen.findByText("Nothing recorded yet")).toBeInTheDocument();
  });
});

describe("AuditLogPage: on phones (#56)", () => {
  beforeEach(() => setWidth(375));
  afterEach(() => resetWidth());

  it("lists events as rows, not a table", async () => {
    mockEvents();
    renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("admin") });
    await screen.findByText("Sign-in failed");
    expect(screen.queryByRole("table")).toBeNull();
    const row = screen.getByText("Sign-in failed").closest("li")!;
    expect(within(row).getByText(/mallory@acme.test/)).toBeInTheDocument();
    expect(within(row).getByText("Failed")).toBeInTheDocument();
  });

  it("filters by outcome in the sheet and removes it with the chip", async () => {
    const seen = mockEvents();
    const { user } = renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("admin") });
    await screen.findByText("Sign-in failed");
    await user.click(screen.getByRole("button", { name: "Filter" }));
    await user.click(await screen.findByRole("combobox", { name: "Filter by result" }));
    await user.click(await screen.findByRole("option", { name: "Failed" }));
    await waitFor(() => expect(seen.at(-1)!.get("outcome")).toBe("failure"));
    await user.click(screen.getByRole("button", { name: "Show events" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByText("Result:")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove filter: Result" }));
    await waitFor(() => expect(seen.at(-1)!.get("outcome")).toBeNull());
  });
});

describe("AuditLogPage: at 1024 px", () => {
  beforeEach(() => setWidth(1024));
  afterEach(() => resetWidth());
  it("still has the table", async () => {
    mockEvents();
    renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("admin") });
    expect(await screen.findByRole("table", { name: "Audit log" })).toBeInTheDocument();
  });
});

describe("AuditLogPage: find box tap target", () => {
  afterEach(() => resetWidth());

  it.each([
    [375, true],
    [1024, false],
  ])("at %i px, min-h-11 is %s", async (width, expected) => {
    setWidth(width);
    mockEvents();
    renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("admin") });
    await screen.findByText("Sign-in failed");
    expect(screen.getByRole("searchbox", { name: "Search by email" }).classList.contains("min-h-11")).toBe(expected);
  });
});

describe("AuditLogPage: types, dates, export and call filter (#71)", () => {
  it("sends the type and 'Not sent' result", async () => {
    const seen = mockEvents();
    const { user } = renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("admin") });
    await screen.findByRole("table", { name: "Audit log" });
    await user.click(screen.getByRole("combobox", { name: "Filter by type" }));
    await user.click(await screen.findByRole("option", { name: "Messages and shares" }));
    await user.click(screen.getByRole("combobox", { name: "Filter by result" }));
    await user.click(await screen.findByRole("option", { name: "Not sent" }));
    await waitFor(() => {
      expect(seen.at(-1)?.get("category")).toBe("messages");
      expect(seen.at(-1)?.get("outcome")).toBe("skipped");
    });
  });

  it("sends the date range", async () => {
    const seen = mockEvents();
    const { user } = renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("admin") });
    await screen.findByRole("table", { name: "Audit log" });
    await user.type(screen.getByLabelText("From"), "2026-12-01");
    await user.type(screen.getByLabelText("To"), "2026-12-15");
    await waitFor(() => {
      expect(seen.at(-1)?.get("date_from")).toBe("2026-12-01");
      expect(seen.at(-1)?.get("date_to")).toBe("2026-12-15");
    });
  });

  it("exports with the same filters", async () => {
    mockEvents();
    const { user } = renderPage(<AuditLogPage />, { path: "/audit?call=12", me: makeMe("admin") });
    await screen.findByRole("table", { name: "Audit log" });
    await user.type(screen.getByLabelText("From"), "2026-12-01");
    await user.click(screen.getByRole("combobox", { name: "Filter by result" }));
    await user.click(await screen.findByRole("option", { name: "Failed" }));
    await waitFor(() => {
      const href = screen.getByRole("link", { name: "Export CSV" }).getAttribute("href")!;
      const url = new URL(href, "http://x");
      expect(url.pathname).toBe("/api/audit-events/export");
      expect(url.searchParams.get("call")).toBe("12");
      expect(url.searchParams.get("outcome")).toBe("failure");
      expect(url.searchParams.get("date_from")).toBe("2026-12-01");
      expect(url.searchParams.get("page")).toBeNull();
    });
  });

  it("shows a call chip from a link and drops it when removed", async () => {
    const seen = mockEvents();
    const { user } = renderPage(<AuditLogPage />, { path: "/audit?call=12", me: makeMe("admin") });
    await screen.findByRole("table", { name: "Audit log" });
    expect(seen.at(-1)?.get("call")).toBe("12");
    expect(screen.getByText("Call #12")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove filter: Call #12" }));
    await waitFor(() => expect(seen.at(-1)?.get("call")).toBeNull());
    expect(screen.queryByText("Call #12")).toBeNull();
  });
});
