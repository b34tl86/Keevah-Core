import { formatPhone } from "./phone";

describe("formatPhone", () => {
  it.each([
    ["+971505550101", "+971 50 555 0101"], // a UAE mobile
    ["+97145550101", "+971 4 555 0101"], // a Dubai landline
    ["0505550101", "050 555 0101"], // a mobile as dialled in the UAE
    ["1001", "1001"], // an extension
    ["+442071234567", "+442071234567"], // another country: as given
    ["", ""],
  ])("%j -> %j", (value, expected) => {
    expect(formatPhone(value)).toBe(expected);
  });

  it("regroups a UAE number written with spaces or hyphens", () => {
    expect(formatPhone("+971 50-555-0101")).toBe("+971 50 555 0101");
    expect(formatPhone("050-555-0101")).toBe("050 555 0101");
    expect(formatPhone("04 555 0101")).toBe("04 555 0101");
  });

  it("groups a UAE number written without the +", () => {
    expect(formatPhone("971505550101")).toBe("+971 50 555 0101");
    expect(formatPhone("00971505550101")).toBe("+971 50 555 0101");
    expect(formatPhone("0097145550101")).toBe("+971 4 555 0101");
    expect(formatPhone("00971 50 555 0101")).toBe("+971 50 555 0101");
  });

  it("returns other strings exactly as given", () => {
    for (const value of ["441234567890", "0044123456789", "9715055501", "97150555010199", "anonymous", " 12345 "]) {
      expect(formatPhone(value)).toBe(value);
    }
  });

  it("never mangles anything else", () => {
    for (const value of ["anonymous", "Withheld", "+44 20 7123 4567", "ask for Sam after 5", "+9715055501", "800123"]) {
      expect(formatPhone(value)).toBe(value);
    }
  });
});
