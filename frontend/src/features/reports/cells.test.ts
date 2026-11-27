import { col } from "./test-utils";
import type { DateFormat, DurationFormat } from "./types";
import { formatCell, isNumeric } from "./cells";

it("formats each kind of cell", () => {
  expect(formatCell(col("x", "X", "int"), 1234, "UTC")).toBe("1,234");
  expect(formatCell(col("x", "X", "percent"), 0.463, "UTC")).toBe("46%");
  expect(formatCell(col("x", "X", "duration"), 65, "UTC")).toBe("1:05");
  expect(formatCell(col("x", "X", "datetime"), "2026-11-24T10:05:00", "Asia/Dubai")).toBe("24 Nov 2026, 14:05");
  expect([true, false].map((v) => formatCell(col("x", "X", "bool"), v, "UTC"))).toEqual(["Yes", "No"]);
  expect(formatCell(col("x", "X", "int"), null, "UTC")).toBe("—");
  expect(formatCell(col("x", "X", "text"), "Sales", "UTC")).toBe("Sales");
  expect([isNumeric("percent"), isNumeric("duration"), isNumeric("text")]).toEqual([true, true, false]);
});
it("follows a custom report's formats, and leaves ready-made reports alone", () => {
  const at = col("t", "T", "datetime"), d = col("d", "D", "duration");
  const f = (date: DateFormat, duration: DurationFormat) => ({ date, duration });
  expect(formatCell(at, "2026-11-24T09:05:00", "UTC", f("dd/mm/yyyy", "m:ss"))).toBe("24/11/2026 09:05");
  expect(formatCell(at, "2026-11-24T09:05:00", "UTC", f("d mmm yyyy", "m:ss"))).toBe("24 Nov 2026 09:05");
  expect(formatCell(at, "2026-11-24T09:05:00", "UTC", f("yyyy-mm-dd", "m:ss"))).toBe("2026-11-24 09:05");
  // On the report's clock, as the server writes it: 09:05 UTC is 13:05 in Dubai; the 4th of the month has no leading 0.
  expect(formatCell(at, "2026-11-04T21:05:00", "Asia/Dubai", f("d mmm yyyy", "m:ss"))).toBe("5 Nov 2026 01:05");
  expect(formatCell(d, 222, "UTC", f("yyyy-mm-dd", "h:mm:ss"))).toBe("0:03:42");
  expect(formatCell(d, 222, "UTC", f("yyyy-mm-dd", "seconds"))).toBe("222");
  expect(formatCell(d, 3725, "UTC", f("yyyy-mm-dd", "m:ss"))).toBe("1:02:05");
  expect(formatCell(d, null, "UTC", f("yyyy-mm-dd", "seconds"))).toBe("—");
  expect(formatCell(at, "2026-11-24T09:05:00", "UTC")).toBe("24 Nov 2026, 09:05");
  expect(formatCell(at, "2026-11-24T09:05:00", "UTC", null)).toBe("24 Nov 2026, 09:05");
});
