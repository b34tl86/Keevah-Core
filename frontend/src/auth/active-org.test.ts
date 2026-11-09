import { ACTIVE_ORG_KEY, getActiveOrgId, setActiveOrgId, withActiveOrg } from "./active-org";

describe("active organisation", () => {
  it("keeps one organisation per tab, seeded from the last one used", () => {
    localStorage.setItem(ACTIVE_ORG_KEY, "9");
    expect(getActiveOrgId()).toBe(9);
    setActiveOrgId(7);
    sessionStorage.setItem(ACTIVE_ORG_KEY, "7");
    localStorage.setItem(ACTIVE_ORG_KEY, "9"); // another tab chose 9
    expect(getActiveOrgId()).toBe(7);
  });

  it("adds tenant_id to a URL that has none", () => {
    setActiveOrgId(7);
    expect(withActiveOrg("/api/events/calls")).toBe("/api/events/calls?tenant_id=7");
    expect(withActiveOrg("/api/call-logs/export?q=x")).toBe("/api/call-logs/export?q=x&tenant_id=7");
    expect(withActiveOrg("/api/x?tenant_id=3")).toBe("/api/x?tenant_id=3");
  });

  it("leaves URLs alone when nothing is stored", () => expect(withActiveOrg("/api/events/calls")).toBe("/api/events/calls"));

  it("forgets both at sign-out", () => {
    setActiveOrgId(7);
    setActiveOrgId(null);
    expect(getActiveOrgId()).toBeNull();
  });

  it("ignores a stored value that isn't an id", () => {
    localStorage.setItem(ACTIVE_ORG_KEY, "abc");
    expect(getActiveOrgId()).toBeNull();
  });
});
