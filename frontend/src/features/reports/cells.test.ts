import { col } from "./test-utils";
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
