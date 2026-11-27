import { MAX_FILE_BYTES, MAX_NUMBERS, parseNumberList, readNumberFile } from "./numberList";

it("reads numbers one per line, or separated by commas, and counts what it can't", () => {
  expect(parseNumberList("Phone\n+971 50 123 4567\n\n0501234567, 0501234567;04 234 5678\nanonymous\n201"))
    .toEqual({ numbers: ["+971 50 123 4567", "0501234567", "04 234 5678"], unreadable: 3, tooMany: false });
  expect(parseNumberList(Array.from({ length: 5001 }, (_, i) => `05012${String(i).padStart(5, "0")}`).join("\n")).tooMany).toBe(true);
});
it("reads tabs, Windows line ends and digits in any script, and stops at 5,000", () => {
  expect(parseNumberList("(050) 123-4567\t050.765.4321\r\n٠٥٠١٢٣٤٥٦٧\r\n+971 50 x 1234")).toEqual({
    numbers: ["(050) 123-4567", "050.765.4321", "٠٥٠١٢٣٤٥٦٧"], unreadable: 1, tooMany: false });
  expect(parseNumberList(Array.from({ length: MAX_NUMBERS }, (_, i) => `05012${String(i).padStart(5, "0")}`).join("\n")).tooMany).toBe(false);
  expect(parseNumberList("")).toEqual({ numbers: [], unreadable: 0, tooMany: false });
});
it("refuses a file over 1 MB before reading it", async () => {
  await expect(readNumberFile(new File(["x".repeat(1_048_577)], "n.csv"))).rejects.toThrow("Choose a file of up to 1 MB.");
  await expect(readNumberFile(new File(["x".repeat(MAX_FILE_BYTES)], "n.csv"))).resolves.toHaveLength(MAX_FILE_BYTES);
  await expect(readNumberFile(new File(["0501234567"], "n.csv"))).resolves.toBe("0501234567");
});
it("counts a token over 64 characters as unreadable, as the server caps each number at 64", () => {
  const long = "0".repeat(65);
  expect(parseNumberList(`${long}\n0501234567`)).toEqual({ numbers: ["0501234567"], unreadable: 1, tooMany: false });
  expect(parseNumberList("0".repeat(64)).numbers).toHaveLength(1);
});
it("reads a non-breaking or thin space inside a number as a space", () => {
  expect(parseNumberList("050 123 4567\n050 765 4321\n050 123 4567")).toEqual({
    numbers: ["050 123 4567", "050 765 4321"], unreadable: 0, tooMany: false });
});
