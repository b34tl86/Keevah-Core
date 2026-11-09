import { departmentsLine } from "./copy";

describe("departmentsLine", () => {
  it("names a department-limited person's departments", () => {
    expect(departmentsLine(["billing", "support"])).toBe(
      "You see calls for Billing and Support only. Calls with no department aren't shown.",
    );
    expect(departmentsLine(["front_desk"])).toBe("You see calls for Front desk only. Calls with no department aren't shown.");
    expect(departmentsLine(["a", "b", "c"])).toMatch(/^You see calls for A, B and C only/);
  });
});
