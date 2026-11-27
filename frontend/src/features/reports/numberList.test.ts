import { countNumbers, MAX_FILE_BYTES, MAX_NUMBERS, normaliseNumber, parseNumberList, readNumberFile } from "./numberList";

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
it("puts a number in standard form as the server's e164 does (F21)", () => {
  const forms = ["0501234567", "+971 50 123 4567", "00971501234567", "971501234567", "501234567"];
  expect(forms.map((n) => normaliseNumber(n))).toEqual(Array(5).fill("+971501234567"));
  expect(normaliseNumber("07700 900123", "44")).toBe("+447700900123");
  expect(normaliseNumber("07700 900123", "bad")).toBe("+9717700900123"); // an unusable code falls back to the UAE's
  expect(normaliseNumber("+1 (202) 555-0101")).toBe("+12025550101");
  expect(normaliseNumber("2025550101", "1")).toBe("+12025550101");
  expect([normaliseNumber("123456"), normaliseNumber("0000000"), normaliseNumber("+1234567890123456")]).toEqual([null, null, null]);
});
it("counts the numbers a list holds as the server does: one each, whichever way it was typed (F21)", () => {
  expect(countNumbers(["+971 50 123 4567", "0501234567", "04 234 5678"])).toBe(2);
  expect(countNumbers(["0501234567", "+44 50 123 4567"], "44")).toBe(1);
  expect(countNumbers(["0000000", "0501234567"])).toBe(1);
});
