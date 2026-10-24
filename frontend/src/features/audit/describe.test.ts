import { describe, expect, it } from "vitest";
import type { AuditEvent } from "./api";
import { eventLabel, eventSummary } from "./describe";

function event(action: string, details: Record<string, unknown>): AuditEvent {
  return {
    id: 1, created_at: "2026-10-23T09:00:00", action, outcome: "success", actor_id: 1, actor_email: "a@b.c",
    tenant_id: 1, subject: null, target_type: "tenant", target_id: "1", ip: null, details,
  };
}

describe("organisation events", () => {
  it("have plain-language labels", () => {
    expect(eventLabel("tenant.updated")).toBe("Changed organisation settings");
    expect(eventLabel("tenant.pbx_tested")).toBe("Tested the phone system connection");
  });

  it("summarise changes with readable field names, edits and new passwords (never values)", () => {
    const summary = eventSummary(
      event("tenant.updated", {
        changes: { pbx_host: ["10.0.0.1", "10.0.0.9"], department_extensions: [{ billing: "1001" }, { billing: "1002", sales: "2001" }] },
        edited: ["ai_persona_prompt"],
        credentials_updated: ["ami_password"],
      }),
    );
    expect(summary).toBe(
      "PBX host: 10.0.0.1 → 10.0.0.9; Departments: billing 1001 → billing 1002, sales 2001; Persona edited; New AMI password",
    );
  });

  it("show a connection test's result", () => {
    expect(eventSummary(event("tenant.pbx_tested", { detail: "Login refused" }))).toBe("Login refused");
  });
});

describe("data retention events", () => {
  it("say how many old calls the system deleted", () => {
    expect(eventLabel("call_logs.purged")).toBe("Deleted old calls (data retention)");
    expect(eventSummary(event("call_logs.purged", { deleted: 12, retention_days: 90 }))).toBe("12 calls older than 90 days");
    expect(eventSummary(event("call_logs.purged", { deleted: 1, retention_days: 30 }))).toBe("1 call older than 30 days");
  });

  it("describe a change of period in days, with no period as kept forever", () => {
    expect(eventSummary(event("tenant.updated", { changes: { retention_days: [null, 90] } }))).toBe(
      "Data retention: kept forever → 90 days",
    );
  });
});

describe("email events", () => {
  it("say plainly when a call summary couldn't be emailed, and why", () => {
    expect(eventLabel("call_logs.email_failed")).toBe("Couldn't email a call summary");
    expect(
      eventSummary(event("call_logs.email_failed", { to: "desk@acme.example.com", reason: "Authentication failed: 535" })),
    ).toBe("To desk@acme.example.com: Authentication failed: 535");
    expect(eventLabel("settings.email_settings_updated")).toBe("Changed the email server");
  });
});
