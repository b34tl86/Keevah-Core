import { errorsCsv, rowsCsv } from "./errors-csv";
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

  it("prefixes tab, CR, @ and - starts too", () => {
    const csv = errorsCsv(["A", "B"], [row(2, "error", { A: "@x", B: "-1" }, "\tbad")]);
    expect(csv).toBe("A,B,Problem\r\n'@x,'-1,'\tbad\r\n");
    expect(errorsCsv(["A"], [row(2, "error", { A: "\rx" })])).toBe('A,Problem\r\n"\'\rx",\r\n');
  });
});

describe("rowsCsv", () => {
  it("writes the columns then each row, with no Problem column", () => {
    expect(rowsCsv(["Name", "Extension"], [{ Name: "Sales", Extension: "101" }, { Name: "Ops" }])).toBe(
      "Name,Extension\r\nSales,101\r\nOps,\r\n",
    );
  });

  it("uses the same quote and formula-prefix rules", () => {
    expect(rowsCsv(["Name"], [{ Name: "=1+1" }, { Name: "a, b" }])).toBe("Name\r\n'=1+1\r\n\"a, b\"\r\n");
  });
});
