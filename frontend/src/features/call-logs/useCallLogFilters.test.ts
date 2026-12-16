import { FILTER_KEYS, FILTER_LABELS, isIsoDate, parseCallLogFilters, parsePage } from "./useCallLogFilters";

const parse = (qs: string, canFilterTenant = false) => parseCallLogFilters(new URLSearchParams(qs), canFilterTenant);

describe("parseCallLogFilters", () => {
  it("keeps valid filters, trimmed, and drops blanks", () => {
    expect(parse("q=%20acme%20&caller_id=&caller_name=%20%20&caller_company=Wong&reference_number=INV-1")).toEqual({
      q: "acme",
      caller_company: "Wong",
      reference_number: "INV-1",
    });
  });

  it("drops an unknown outcome", () => {
    expect(parse("disposition=voicemail")).toEqual({ disposition: "voicemail" });
    expect(parse("disposition=bogus")).toEqual({});
    expect(parse("disposition=toString")).toEqual({});
  });

  it("drops impossible dates and an inverted range's end", () => {
    expect(parse("date_from=2026-10-01&date_to=2026-10-31")).toEqual({ date_from: "2026-10-01", date_to: "2026-10-31" });
    expect(parse("date_from=2026-02-30&date_to=10/31/2026")).toEqual({});
    expect(parse("date_from=2026-10-31&date_to=2026-10-01")).toEqual({ date_from: "2026-10-31" });
  });

  it("only lets super admins filter by a numeric organisation", () => {
    expect(parse("tenant_id=7", true)).toEqual({ tenant_id: 7 });
    expect(parse("tenant_id=7", false)).toEqual({});
    expect(parse("tenant_id=abc", true)).toEqual({});
    expect(parse("tenant_id=7.5", true)).toEqual({});
    expect(parse("tenant_id=0", true)).toEqual({});
  });

  it("caps text at the API's length limits", () => {
    expect(parse(`caller_id=${"1".repeat(80)}`).caller_id).toHaveLength(64);
  });
});

describe("isIsoDate", () => {
  it("accepts real calendar days, including early years mid-typing", () => {
    expect(isIsoDate("2024-02-29")).toBe(true);
    expect(isIsoDate("0002-10-23")).toBe(true);
    expect(isIsoDate("2025-02-29")).toBe(false);
    expect(isIsoDate("0000-01-01")).toBe(false);
    expect(isIsoDate("2026-1-01")).toBe(false);
  });
});

describe("parsePage", () => {
  it("defaults anything but a positive integer to 1", () => {
    expect(parsePage("3")).toBe(3);
    expect(parsePage(null)).toBe(1);
    expect(parsePage("0")).toBe(1);
    expect(parsePage("-2")).toBe(1);
    expect(parsePage("2.5")).toBe(1);
    expect(parsePage("abc")).toBe(1);
  });
});

describe("return calls filter", () => {
  it("reads ?return_calls=true, and ignores any other value", () => {
    expect(parse("return_calls=true")).toEqual({ return_calls: true });
    expect(parse("return_calls=1")).toEqual({});
    expect(FILTER_KEYS.indexOf("return_calls")).toBe(FILTER_KEYS.indexOf("needs_attention") + 1);
    expect(FILTER_LABELS.return_calls).toBe("Return calls");
  });
});

describe("meetings filter", () => {
  it("reads ?meetings=true, and ignores any other value", () => {
    expect(parse("meetings=true")).toEqual({ meetings: true });
    expect(parse("meetings=1")).toEqual({});
    expect(FILTER_KEYS.indexOf("meetings")).toBe(FILTER_KEYS.indexOf("return_calls") + 1);
    expect(FILTER_LABELS.meetings).toBe("Meetings");
  });
});
