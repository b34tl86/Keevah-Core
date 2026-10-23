import { elapsedSince, formatClock, formatDateTime, formatDuration, formatLocalTime, formatPercent, getLocalTimeZone, humanize, parseUtc } from "./format";
import { safeNext, loginUrlFor } from "./safe-next";

describe("parseUtc", () => {
  it("treats the API's naive timestamps as UTC", () => {
    expect(parseUtc("2026-10-23T10:00:00")?.toISOString()).toBe("2026-10-23T10:00:00.000Z");
  });
  it("accepts the SSE stream's Python format, with or without an offset", () => {
    expect(parseUtc("2026-10-23 10:00:00")?.toISOString()).toBe("2026-10-23T10:00:00.000Z");
    expect(parseUtc("2026-10-23 10:00:00+00:00")?.toISOString()).toBe("2026-10-23T10:00:00.000Z");
    expect(parseUtc("2026-10-23T12:00:00+02:00")?.toISOString()).toBe("2026-10-23T10:00:00.000Z");
  });
  it("returns null for missing or garbage values", () => {
    expect(parseUtc(null)).toBeNull();
    expect(parseUtc("not a date")).toBeNull();
  });
});

describe("formatDuration (matches the old backend filter)", () => {
  it.each([
    [0, "0s"],
    [null, "0s"],
    [42, "42s"],
    [65, "1m 05s"],
    [187, "3m 07s"],
    [3900, "1h 05m"],
  ])("%s -> %s", (input, expected) => {
    expect(formatDuration(input)).toBe(expected);
  });
});

describe("clock and elapsed time", () => {
  it("formats m:ss and h:mm:ss", () => {
    expect(formatClock(0)).toBe("0:00");
    expect(formatClock(245)).toBe("4:05");
    expect(formatClock(3753)).toBe("1:02:33");
  });
  it("measures elapsed seconds from a UTC start", () => {
    const now = Date.parse("2026-10-23T10:01:30Z");
    expect(elapsedSince("2026-10-23 10:00:00", now)).toBe(90);
    expect(elapsedSince(undefined, now)).toBe(0);
  });
});

describe("display helpers", () => {
  it("formats dates in UTC", () => {
    expect(formatDateTime("2026-10-23T09:05:00")).toBe("23 Oct 2026, 09:05");
    expect(formatDateTime(null)).toBe("—");
  });
  it("formats local time and extracts timezone", () => {
    expect(formatLocalTime(null)).toBe("—");
    expect(typeof formatLocalTime("2026-10-23T09:05:00")).toBe("string");
    expect(formatLocalTime("2026-10-23T09:05:00")).toMatch(/^\d{2}:\d{2}$/);
    expect(typeof getLocalTimeZone()).toBe("string");
    expect(getLocalTimeZone().length).toBeGreaterThan(0);
  });
  it("humanizes identifiers", () => {
    expect(humanize("billing_dispute")).toBe("Billing dispute");
    expect(humanize("")).toBe("—");
  });
  it("formats ratios as whole percentages", () => {
    expect(formatPercent(0.183)).toBe("18%");
    expect(formatPercent(undefined)).toBe("0%");
  });
});

describe("safeNext", () => {
  it.each([
    ["/call-logs?q=acme", "/call-logs?q=acme"],
    ["/settings?tenant_id=3#pbx", "/settings?tenant_id=3#pbx"],
    [null, "/"],
    ["", "/"],
    ["//evil.com", "/"],
    ["/\\evil.com", "/"],
    ["https://evil.com/x", "/"],
    ["javascript:alert(1)", "/"],
    ["/login", "/"],
    ["/login?next=/users", "/"],
  ])("%s -> %s", (raw, expected) => {
    expect(safeNext(raw)).toBe(expected);
  });

  it("builds a login URL that returns to the current page, query included", () => {
    expect(loginUrlFor({ pathname: "/call-logs", search: "?q=acme&page=2", hash: "" })).toBe(
      "/login?next=%2Fcall-logs%3Fq%3Dacme%26page%3D2",
    );
    expect(loginUrlFor({ pathname: "/", search: "", hash: "" })).toBe("/login");
  });
});
