import { possessive } from "./wording";

// The same rule and cases as the server (backend/services/wording.py, tests/test_wording.py).
describe("possessive", () => {
  it.each([
    ["Acme", "Acme's"],
    ["Inkas Armored Vehicles", "Inkas Armored Vehicles'"],
    ["BLISS", "BLISS'"],
    ["Acme ", "Acme's"],
  ])("%j -> %j", (name, expected) => {
    expect(possessive(name)).toBe(expected);
  });
});
