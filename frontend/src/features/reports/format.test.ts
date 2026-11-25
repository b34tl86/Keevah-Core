import { formatDuration } from "./format";

it("reads durations as m:ss, and h:mm:ss from an hour", () => {
  expect([14, 222, 3725, 0, 59.6].map(formatDuration)).toEqual(["0:14", "3:42", "1:02:05", "0:00", "1:00"]);
  expect(formatDuration(null)).toBe("—");
});
