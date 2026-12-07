// "Download rows with errors": built in the browser from the preview, so the person can fix those rows and upload again.
import type { PreviewRow } from "./api";

// The same rule as the server's csv_safe: a cell that starts like a formula gets a ' in front.
const FORMULA_START = ["=", "+", "-", "@", "＝", "＋", "－", "＠"];

function cell(value: string): string {
  const risky = value.startsWith("\t") || value.startsWith("\r") || FORMULA_START.includes(value.trimStart().charAt(0));
  const text = risky ? `'${value}` : value;
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

/** The error rows' values plus a Problem column, as CSV text. */
export function errorsCsv(columns: string[], rows: PreviewRow[]): string {
  const lines = [[...columns, "Problem"].map(cell).join(",")];
  for (const row of rows) {
    if (row.status !== "error") continue;
    lines.push([...columns.map((c) => row.values[c] ?? ""), row.reason ?? ""].map(cell).join(","));
  }
  return lines.join("\r\n") + "\r\n";
}

/** "Shown rows": the rows the find box and filters leave, as CSV text, with the same prefix rule. */
export function rowsCsv(columns: string[], rows: Array<Record<string, string>>): string {
  const lines = [columns.map(cell).join(",")];
  for (const row of rows) lines.push(columns.map((c) => row[c] ?? "").map(cell).join(","));
  return lines.join("\r\n") + "\r\n";
}
