import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMe } from "@/test/render";
import type { Member } from "@/types/api";
import { accessSummary, grantableRoles, membersApi, memberStatus } from "./api";

const member = (overrides: Partial<Member> = {}): Member => ({
  user_id: 5,
  tenant_id: 7,
  email: "ana.kaya@harbourline.test",
  full_name: "Ana Kaya",
  phone: null,
  role: "staff",
  can_read_transcripts: true,
  can_export: false,
  departments: null,
  is_active: true,
  account_active: true,
  two_step_enabled: false,
  invite_status: null,
  shared_account: false,
  created_at: "2026-10-01T09:00:00",
  last_login_at: null,
  can_manage: true,
  can_edit_account: true,
  ...overrides,
});

describe("members api", () => {
  it("summarises access", () => {
    expect(accessSummary({ role: "staff", can_read_transcripts: true, can_export: true, departments: ["sales", "support"] })).toBe(
      "Transcripts · Export · Sales, Support",
    );
    expect(accessSummary({ role: "staff", can_read_transcripts: true, can_export: false, departments: null })).toBe(
      "Transcripts · All departments",
    );
    expect(accessSummary({ role: "owner", can_read_transcripts: true, can_export: true, departments: null })).toBe("Full access");
  });

  it("offers only the roles the actor may grant", () => {
    expect(grantableRoles(makeMe("admin"))).toEqual(["admin", "manager", "staff"]);
    expect(grantableRoles(makeMe("owner"))).toEqual(["owner", "admin", "manager", "staff"]);
    expect(grantableRoles(makeMe("super_admin"))).toEqual(["owner", "admin", "manager", "staff"]);
    expect(grantableRoles(makeMe("manager"))).toEqual([]);
  });

  it("says each member's status", () => {
    expect(memberStatus(member())).toBe("Active");
    expect(memberStatus(member({ invite_status: "pending" }))).toBe("Invited");
    expect(memberStatus(member({ invite_status: "failed" }))).toBe("Invite failed");
    expect(memberStatus(member({ is_active: false, invite_status: "pending" }))).toBe("Switched off");
    expect(memberStatus(member({ account_active: false }))).toBe("Switched off");
  });

  it("talks to the organisation's members routes", async () => {
    const seen: string[] = [];
    const record = ({ request }: { request: Request }) => {
      seen.push(`${request.method} ${new URL(request.url).pathname}`);
      return request.method === "DELETE" || request.url.includes("/two-step/")
        ? new HttpResponse(null, { status: 204 })
        : HttpResponse.json(member());
    };
    server.use(
      http.put("/api/tenants/7/members/5", record),
      http.post("/api/tenants/7/members/5/invite", record),
      http.put("/api/tenants/7/members/5/account", record),
      http.post("/api/tenants/7/members/5/two-step/reset", record),
      http.delete("/api/tenants/7/members/5", record),
    );
    await membersApi.update(7, 5, { can_export: true });
    await membersApi.resend(7, 5);
    await membersApi.updateAccount(7, 5, { full_name: "Ana K" });
    await membersApi.resetTwoStep(7, 5);
    await membersApi.remove(7, 5);
    expect(seen).toEqual([
      "PUT /api/tenants/7/members/5",
      "POST /api/tenants/7/members/5/invite",
      "PUT /api/tenants/7/members/5/account",
      "POST /api/tenants/7/members/5/two-step/reset",
      "DELETE /api/tenants/7/members/5",
    ]);
  });
});
