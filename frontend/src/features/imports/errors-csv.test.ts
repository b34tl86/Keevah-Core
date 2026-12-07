import { errorsCsv } from "./errors-csv";
import type { PreviewRow } from "./api";

const row = (line: number, status: PreviewRow["status"], values: Record<string, string>, reason: string | null = null): PreviewRow => ({
  line, status, reason, values,
});

describe("errorsCsv", () => {
  it("holds only the error rows, with a Problem column", () => {
    const csv = errorsCsv(["Name", "Extension"], [
      row(2, "new", { Name: "Ok", Extension: "100" }),
      row(3, "error", { Name: "Bad", Extension: "x" }, "Extension must be digits"),
    ]);
    expect(csv).toBe("Name,Extension,Problem\r\nBad,x,Extension must be digits\r\n");
  });

  it("prefixes a value that starts like a formula, and quotes commas and quotes", () => {
    const csv = errorsCsv(["Name"], [row(2, "error", { Name: "=HYPERLINK(\"x\",\"y\")" }, "+bad, really")]);
    expect(csv).toBe("Name,Problem\r\n\"'=HYPERLINK(\"\"x\"\",\"\"y\"\")\",\"'+bad, really\"\r\n");
  });
});
