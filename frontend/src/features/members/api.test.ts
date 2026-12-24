import { http, HttpResponse } from "msw";
import { server } from "@/test/msw";
import { makeMember as member } from "@/test/roles";
import { accessSummary, effectiveCaps, EXTRA_ACCESS, withImpliedView, hasSwitches, membersApi, memberStatus, rolesApi } from "./api";

describe("members api", () => {
  it("summarises access", () => {
    expect(accessSummary({ full_access: false, can_read_transcripts: true, can_export: true, departments: ["sales", "support"] })).toBe(
      "Transcripts · Export · Sales, Support",
    );
    expect(accessSummary({ full_access: false, can_read_transcripts: true, can_export: false, departments: null })).toBe(
      "Transcripts · All departments",
    );
    expect(accessSummary({ full_access: true, can_read_transcripts: true, can_export: true, departments: null })).toBe("Full access");
  });

  it("adds what someone has been given on top of their role", () => {
    const base = { full_access: false, can_read_transcripts: true, can_export: false, departments: null };
    expect(accessSummary({ ...base, extra_caps: ["contacts.edit", "contacts.view"] })).toBe("Transcripts · All departments · Contacts: edit");
    expect(accessSummary({ ...base, extra_caps: ["contacts.view"] })).toBe("Transcripts · All departments · Contacts: view");
    expect(accessSummary({ ...base, extra_caps: ["appointments.view", "contacts.delete", "contacts.view"] })).toBe(
      "Transcripts · All departments · Contacts: delete · Appointments",
    );
    expect(accessSummary({ ...base, extra_caps: [] })).toBe("Transcripts · All departments");
    expect(accessSummary({ ...base, extra_caps: ["settings.sharing", "settings.staff"] })).toBe(
      "Transcripts · All departments · Staff directory · Emailing calls",
    );
    expect(accessSummary({ ...base, extra_caps: ["calls.resend_email", "settings.sharing"] })).toBe(
      "Transcripts · All departments · Emailing calls · Sharing calls",
    );
    expect(EXTRA_ACCESS.find((e) => e.cap === "calls.resend_email")).toEqual({
      cap: "calls.resend_email",
      label: "Email and share calls",
      hint: "Email a call's details, summary and, when they can read transcripts, the transcript, to members and staff-directory people.",
    });
    expect(accessSummary({ ...base, extra_caps: ["guide.ask", "guide.view"] })).toBe("Transcripts · All departments · Ask for help");
    expect(accessSummary({ ...base, extra_caps: ["guide.view"] })).toBe("Transcripts · All departments · About Keevah");
    expect(accessSummary({ ...base, extra_caps: ["appointments.manage", "appointments.view"] })).toBe("Transcripts · All departments · Appointments: manage");
    expect(withImpliedView(["appointments.manage"])).toEqual(["appointments.manage", "appointments.view"]);
    expect(withImpliedView(["guide.ask"])).toEqual(["guide.ask", "guide.view"]);
    expect(EXTRA_ACCESS.filter((e) => e.cap.startsWith("guide.")).map((e) => e.label)).toEqual(["About Keevah", "Ask for help"]);
    expect(withImpliedView(["calls.meetings_outside"])).toEqual(["calls.meetings", "calls.meetings_outside"]);
    expect(accessSummary({ ...base, extra_caps: ["calls.meetings", "calls.meetings_outside"] })).toBe("Transcripts · All departments · Meetings: outside numbers");
  });

  it("joins extra access into what they can do, with view implied", () => {
    const held = effectiveCaps(["calls.view"], false, {
      can_read_transcripts: true,
      can_export: false,
      departments: null,
      extra_caps: ["contacts.edit", "appointments.view"],
    });
    expect([...held].sort()).toEqual(["appointments.view", "calls.view", "contacts.edit", "contacts.view"]);
  });

  it("has switches only for roles without full access", () => {
    expect(hasSwitches({ full_access: false })).toBe(true);
    expect(hasSwitches({ full_access: true })).toBe(false);
    expect(hasSwitches(undefined)).toBe(false);
  });

  it("talks to the organisation's roles routes", async () => {
    const seen: string[] = [];
    const record = ({ request }: { request: Request }) => {
      const url = new URL(request.url);
      seen.push(`${request.method} ${url.pathname}?${url.searchParams.get("tenant_id")}`);
      return request.method === "DELETE" ? new HttpResponse(null, { status: 204 }) : HttpResponse.json({});
    };
    server.use(
      http.post("/api/roles", record),
      http.patch("/api/roles/20", record),
      http.post("/api/roles/20/duplicate", record),
      http.delete("/api/roles/20", record),
    );
    await rolesApi.create(7, { name: "Desk", description: "", caps: ["calls.view"] });
    await rolesApi.update(7, 20, { caps: [] });
    await rolesApi.duplicate(7, 20);
    await rolesApi.remove(7, 20);
    expect(seen).toEqual(["POST /api/roles?7", "PATCH /api/roles/20?7", "POST /api/roles/20/duplicate?7", "DELETE /api/roles/20?7"]);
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

describe("effectiveCaps: the staff list", () => {
  const all = { can_read_transcripts: true, can_export: true, departments: null };
  it("comes with editing departments, and goes with a department limit unless given to the person", () => {
    expect(effectiveCaps(["settings.departments"], false, all).has("settings.staff")).toBe(true);
    expect(effectiveCaps(["settings.departments"], false, { ...all, departments: ["sales"] }).has("settings.staff")).toBe(false);
    const own = { ...all, departments: ["sales"], extra_caps: ["settings.staff" as const] };
    expect(effectiveCaps(["calls.view"], false, own).has("settings.staff")).toBe(true);
  });

  it("never narrows who calls can be emailed to, given to the person or in their role", () => {
    const limited = { ...all, departments: ["sales"] };
    expect(effectiveCaps(["calls.view"], false, { ...limited, extra_caps: ["settings.sharing"] }).has("settings.sharing")).toBe(true);
    expect(effectiveCaps(["calls.view", "settings.sharing"], false, limited).has("settings.sharing")).toBe(true);
    expect(effectiveCaps(["settings.departments"], false, all).has("settings.sharing")).toBe(false); // nothing brings it
  });
});

// backend/permissions.py effective_caps: the What they can do panel must never claim more than the server allows.
describe("effectiveCaps: the switches, as the server applies them", () => {
  const all = { can_read_transcripts: true, can_export: true, departments: null };
  const role = ["calls.view", "calls.export", "reports.view", "reports.export", "reports.schedule", "callers.data_requests"] as const;

  it("takes caller data requests away with a department limit, since they span every department", () => {
    expect(effectiveCaps(role, false, all).has("callers.data_requests")).toBe(true);
    expect(effectiveCaps(role, false, { ...all, departments: ["sales"] }).has("callers.data_requests")).toBe(false);
  });

  it("takes report exports and schedules away with export off, not only call exports", () => {
    const held = effectiveCaps(role, false, { ...all, can_export: false });
    expect(held.has("calls.export")).toBe(false);
    expect(held.has("reports.export")).toBe(false);
    expect(held.has("reports.schedule")).toBe(false);
    expect(held.has("reports.view")).toBe(true);
  });

  it("gives the role's own capabilities what they imply, as the server does (with_implied)", () => {
    const held = effectiveCaps(["contacts.edit", "guide.ask"], false, all);
    expect(held.has("contacts.view")).toBe(true);
    expect(held.has("guide.view")).toBe(true);
  });

  it("leaves Owners and Admins every capability their role has, whatever the switches say", () => {
    const held = effectiveCaps(role, true, { can_read_transcripts: false, can_export: false, departments: ["sales"] });
    expect([...held].sort()).toEqual([...role].sort());
  });
});
