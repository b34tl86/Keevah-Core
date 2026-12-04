import { withCaps } from "@/test/caps";
import { makeMe } from "@/test/render";
import type { Me } from "@/types/api";
import { NAV_GROUPS, navItemVisible } from "./nav";

const labels = (me: Me) =>
  NAV_GROUPS.flatMap((g) => g.items)
    .filter((i) => navItemVisible(i, me))
    .map((i) => i.label);

const switchedOff = (me: Me): Me => ({ ...me, active: me.active && { ...me.active, appointments_enabled: false } });

describe("NAV_GROUPS", () => {
  it("shows each person what their capabilities allow", () => {
    expect(labels(makeMe("super_admin"))).toEqual(["Group dashboard", "Call logs", "Appointments", "Reports", "Settings", "Audit log", "System health"]);
    expect(labels(makeMe("owner"))).toEqual(["Overview", "Call logs", "Appointments", "Reports", "Settings", "Audit log"]);
    expect(labels(makeMe("admin"))).toEqual(["Overview", "Call logs", "Appointments", "Reports", "Settings", "Audit log"]);
    // Appointments is its own permission now: a Manager or Staff member needs View appointments.
    expect(labels(makeMe("manager"))).toEqual(["Overview", "Call logs", "Reports", "Settings"]);
    expect(labels(makeMe("staff"))).toEqual(["Overview", "Call logs"]);
  });

  it("shows Appointments to anyone given View appointments", () => {
    expect(labels(withCaps(makeMe("staff"), { add: ["appointments.view"] }))).toContain("Appointments");
  });

  it("hides Appointments when the organisation has it switched off, operators included", () => {
    expect(labels(switchedOff(makeMe("owner")))).not.toContain("Appointments");
    expect(labels(switchedOff(makeMe("super_admin", { active: makeMe("owner").active })))).not.toContain("Appointments");
  });

  it("opens Settings for someone who can only use Contacts", () => {
    const contactsOnly = withCaps(makeMe("staff"), { add: ["contacts.view"] });
    expect(labels(contactsOnly)).toContain("Settings");
    expect(labels(makeMe("staff"))).not.toContain("Settings");
  });
});
