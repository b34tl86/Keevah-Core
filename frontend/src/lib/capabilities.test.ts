import { capsFor, ROLE_CAPS } from "@/test/caps";
import { makeMe } from "@/test/render";
import { can, canAny } from "./capabilities";

describe("capabilities", () => {
  it("lets operators do everything", () => expect(can(makeMe("super_admin"), "audit.view")).toBe(true));

  it("reads the active organisation's capabilities", () => {
    expect(can(makeMe("staff"), "calls.export")).toBe(false);
    expect(can(makeMe("staff"), "calls.mark_returned")).toBe(true);
    expect(canAny(makeMe("manager"), ["members.view", "settings.view"])).toBe(true);
    expect(canAny(makeMe("manager"), ["members.view", "audit.view"])).toBe(false);
    expect(can(makeMe("manager"), "reports.export")).toBe(true);
    expect(can(makeMe("manager"), "reports.build")).toBe(true);
    expect(can(makeMe("manager"), "reports.share")).toBe(false);
    expect(can(makeMe("manager"), "reports.schedule")).toBe(true);
    expect(can(makeMe("receptionist"), "reports.view")).toBe(false);
  });

  it("treats Appointments as off for everyone, operators included, when the organisation has switched it off", () => {
    const off = (me: ReturnType<typeof makeMe>) => ({ ...me, active: me.active && { ...me.active, appointments_enabled: false } });
    expect(can(makeMe("owner"), "appointments.view")).toBe(true);
    expect(can(off(makeMe("owner")), "appointments.view")).toBe(false);
    expect(can(off(makeMe("owner")), "appointments.manage")).toBe(false);
    expect(can(off(makeMe("super_admin", { active: makeMe("owner").active })), "appointments.view")).toBe(false);
    expect(can(off(makeMe("owner")), "contacts.view")).toBe(true);
    // An operator who hasn't named an organisation is not in one.
    expect(can(makeMe("super_admin"), "appointments.view")).toBe(true);
  });

  it("allows nothing without an active organisation", () => {
    expect(can(makeMe("owner", { active: null }), "calls.view")).toBe(false);
    expect(can(null, "calls.view")).toBe(false);
  });
});

describe("makeMe", () => {
  it("gives Staff the role's capabilities with export switched off", () => {
    expect(makeMe("staff").active?.capabilities).toEqual(ROLE_CAPS.staff.filter((c) => c !== "calls.export"));
    expect(makeMe("owner").active?.capabilities).toHaveLength(38);
    expect(makeMe("manager").active?.capabilities).toEqual(capsFor("manager"));
  });

  it("treats the old viewer as Staff", () => expect(makeMe("viewer").active?.role).toBe("staff"));
});
