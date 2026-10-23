import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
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
    await user.click(await screen.findByRole("option", { name: "Sign-ins & passwords" }));
    await waitFor(() => expect(seen.at(-1)?.get("category")).toBe("auth"));
    expect(seen.at(-1)?.get("page")).toBe("1");
  });

  it("explains an empty log", async () => {
    mockEvents([]);
    renderPage(<AuditLogPage />, { path: "/audit", me: makeMe("admin") });
    expect(await screen.findByText("Nothing recorded yet")).toBeInTheDocument();
  });
});
