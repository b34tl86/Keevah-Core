import { NAV_GROUPS } from "./nav";

const homeFor = (role: "super_admin" | "admin") =>
  NAV_GROUPS.flatMap((g) => g.items).find((item) => item.to === "/" && item.roles.includes(role));

describe("NAV_GROUPS", () => {
  it("names the super admin's home after its page, the group dashboard", () => {
    expect(homeFor("super_admin")?.label).toBe("Group dashboard");
  });

  it("keeps client staff's home as their overview", () => {
    expect(homeFor("admin")?.label).toBe("Overview");
  });
});
