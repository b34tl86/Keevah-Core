import { departmentsLine, returnCallLine } from "./copy";

describe("departmentsLine", () => {
  it("names a department-limited person's departments", () => {
    expect(departmentsLine(["billing", "support"])).toBe(
      "You see calls for Billing and Support only. Calls with no department aren't shown.",
    );
    expect(departmentsLine(["front_desk"])).toBe("You see calls for Front desk only. Calls with no department aren't shown.");
    expect(departmentsLine(["a", "b", "c"])).toMatch(/^You see calls for A, B and C only/);
  });
});

describe("returnCallLine", () => {
  it.each([
    ["put_through", "Returning a call from ext 201 · put through"],
    ["message", "Returning a call from ext 201 · message taken"],
    ["declined", "Returning a call from ext 201 · caller said no"],
    [null, "Returning a call from ext 201"],
  ] as const)("returnCallLine(%s)", (outcome, text) => {
    expect(returnCallLine({ extension: "201", confirmed: true, outcome })).toBe(text);
  });
});
