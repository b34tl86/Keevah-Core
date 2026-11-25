import { makeMe } from "@/test/render";
import type { Me } from "@/types/api";
import { NAV_GROUPS, navItemVisible } from "./nav";

const labels = (me: Me) =>
  NAV_GROUPS.flatMap((g) => g.items)
    .filter((i) => navItemVisible(i, me))
    .map((i) => i.label);

describe("NAV_GROUPS", () => {
  it("shows each person what their capabilities allow", () => {
    expect(labels(makeMe("super_admin"))).toEqual(["Group dashboard", "Call logs", "Appointments", "Reports", "Settings", "Audit log", "System health"]);
    expect(labels(makeMe("owner"))).toEqual(["Overview", "Call logs", "Appointments", "Reports", "Settings", "Audit log"]);
    expect(labels(makeMe("admin"))).toEqual(["Overview", "Call logs", "Appointments", "Reports", "Settings", "Audit log"]);
    expect(labels(makeMe("manager"))).toEqual(["Overview", "Call logs", "Appointments", "Reports", "Settings"]);
    expect(labels(makeMe("staff"))).toEqual(["Overview", "Call logs", "Appointments"]);
  });
});
