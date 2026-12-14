import { withCaps } from "@/test/caps";
import { makeMe } from "@/test/render";
import type { Me } from "@/types/api";
import { NAV_GROUPS, moreItems, navItemVisible, phoneTabs } from "./nav";

const labels = (me: Me) =>
  NAV_GROUPS.flatMap((g) => g.items)
    .filter((i) => navItemVisible(i, me))
    .map((i) => i.label);

const switchedOff = (me: Me): Me => ({ ...me, active: me.active && { ...me.active, appointments_enabled: false } });

describe("NAV_GROUPS", () => {
  it("shows each person what their capabilities allow", () => {
    expect(labels(makeMe("super_admin"))).toEqual(["Group dashboard", "Call logs", "Appointments", "Reports", "Settings", "Audit log", "System health", "About Keevah"]);
    expect(labels(makeMe("owner"))).toEqual(["Overview", "Reception", "Call logs", "Appointments", "Reports", "Settings", "Audit log", "About Keevah"]);
    expect(labels(makeMe("admin"))).toEqual(["Overview", "Reception", "Call logs", "Appointments", "Reports", "Settings", "Audit log", "About Keevah"]);
    // Appointments is its own permission now: a Manager or Staff member needs View appointments.
    expect(labels(makeMe("manager"))).toEqual(["Overview", "Reception", "Call logs", "Reports", "Settings", "About Keevah"]);
    expect(labels(makeMe("staff"))).toEqual(["Overview", "Reception", "Call logs", "About Keevah"]);
  });

  it("shows Appointments to anyone given View appointments", () => {
    expect(labels(withCaps(makeMe("staff"), { add: ["appointments.view"] }))).toContain("Appointments");
  });

  it("hides Appointments when the organisation has it switched off, operators included", () => {
    expect(labels(switchedOff(makeMe("owner")))).not.toContain("Appointments");
    expect(labels(switchedOff(makeMe("super_admin", { active: makeMe("owner").active })))).not.toContain("Appointments");
  });

  it("shows About Keevah, in Manage, only to someone with About Keevah (guide.view)", () => {
    const manage = NAV_GROUPS.find((g) => g.label === "Manage")!;
    expect(manage.items.find((i) => i.label === "About Keevah")).toMatchObject({ to: "/about", cap: "guide.view" });
    const without = withCaps(makeMe("staff"), { remove: ["guide.view", "guide.ask"] });
    expect(labels(without)).not.toContain("About Keevah");
    expect(labels(makeMe("receptionist"))).toContain("About Keevah");
  });

  it("opens Settings for someone who can only use Contacts", () => {
    const contactsOnly = withCaps(makeMe("staff"), { add: ["contacts.view"] });
    expect(labels(contactsOnly)).toContain("Settings");
    expect(labels(makeMe("staff"))).not.toContain("Settings");
  });
});

describe("phoneTabs and moreItems", () => {
  const tabLabels = (me: Me) => phoneTabs(me).map((t) => t.label);
  const moreLabels = (me: Me) => moreItems(me).flatMap((g) => g.items.map((i) => i.label));

  it("gives an owner all four tabs, and a member without calls.view Dashboard and More", () => {
    expect(tabLabels(makeMe("owner"))).toEqual(["Dashboard", "Calls", "Messages", "More"]);
    const noCalls = withCaps(makeMe("staff"), { remove: ["calls.view"] });
    expect(tabLabels(noCalls)).toEqual(["Dashboard", "More"]);
  });

  it("lists what the tabs leave out, then My account", () => {
    expect(moreLabels(makeMe("owner"))).toEqual(["Reception", "Appointments", "Reports", "Settings", "Audit log", "About Keevah", "My account"]);
  });

  it("lists About Keevah on a phone's More page only with guide.view", () => {
    expect(moreLabels(makeMe("staff"))).toContain("About Keevah");
    expect(moreLabels(withCaps(makeMe("staff"), { remove: ["guide.view", "guide.ask"] }))).not.toContain("About Keevah");
  });

  it("gives an operator System health", () => {
    expect(moreLabels(makeMe("super_admin"))).toContain("System health");
  });
});
