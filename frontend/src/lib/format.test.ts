import {
  elapsedSince,
  formatCalendarDay,
  formatClock,
  formatDateTime,
  formatDateTimeWithZone,
  formatDuration,
  formatLasted,
  formatPercent,
  formatSize,
  formatTime,
  humanize,
  parseUtc,
  setDisplayTimeZone,
  zoneLabel,
} from "./format";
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

describe("the organisation's time zone", () => {
  afterEach(() => setDisplayTimeZone("UTC"));

  it("shows times in the organisation's zone, with its short name where a time stands alone", () => {
    setDisplayTimeZone("Asia/Dubai");
    expect(formatDateTime("2026-10-23T20:30:00")).toBe("24 Oct 2026, 00:30");
    expect(formatTime("2026-10-23T20:30:00")).toBe("00:30");
    expect(formatDateTimeWithZone("2026-10-23T20:30:00")).toBe("24 Oct 2026, 00:30 GST");
    expect(zoneLabel()).toBe("GST");
  });

  it("names the zone as it was at that moment, summer time included", () => {
    setDisplayTimeZone("Europe/London");
    expect(formatDateTimeWithZone("2026-07-01T09:00:00")).toBe("01 Jul 2026, 10:00 BST");
    expect(formatDateTimeWithZone("2026-12-01T09:00:00")).toBe("01 Dec 2026, 09:00 GMT");
  });

  it("falls back to UTC when there is no zone or the browser doesn't know it", () => {
    setDisplayTimeZone("Mars/Olympus");
    expect(zoneLabel()).toBe("UTC");
    setDisplayTimeZone(null);
    expect(zoneLabel()).toBe("UTC");
  });

  it("shows a filter's calendar day as written, whatever the zone", () => {
    setDisplayTimeZone("America/New_York");
    expect(formatCalendarDay("2026-10-24")).toBe("24 Oct 2026");
  });
});

describe("display helpers", () => {
  it("formats dates in UTC", () => {
    expect(formatDateTime("2026-10-23T09:05:00")).toBe("23 Oct 2026, 09:05");
    expect(formatDateTime(null)).toBe("—");
  });
  it("humanizes identifiers", () => {
    expect(humanize("billing_dispute")).toBe("Billing dispute");
    expect(humanize("")).toBe("—");
  });
  it("formats ratios as whole percentages", () => {
    expect(formatPercent(0.183)).toBe("18%");
    expect(formatPercent(undefined)).toBe("0%");
  });
  it("formats file sizes in the units the backup's own detail line uses", () => {
    expect(formatSize(812)).toBe("812 B");
    expect(formatSize(1024)).toBe("1.0 KB");
    expect(formatSize(13_002_342)).toBe("12.4 MB");
    expect(formatSize(5 * 1024 ** 3)).toBe("5.0 GB");
    expect(formatSize(3 * 1024 ** 4)).toBe("3.0 TB");
  });
  it("says how long something lasted, to the minute", () => {
    expect(formatLasted(20)).toBe("under a minute");
    expect(formatLasted(12 * 60)).toBe("12 min");
    expect(formatLasted(3 * 3600 + 5 * 60)).toBe("3h 05m");
    expect(formatLasted(24 * 3600)).toBe("1 day");
    expect(formatLasted(52 * 3600)).toBe("2 days 4h");
    expect(formatLasted(-5)).toBe("under a minute");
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
