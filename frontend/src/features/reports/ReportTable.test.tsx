import { render, screen, within } from "@testing-library/react";
import { ReportTable } from "./ReportTable";
import { col } from "./test-utils";
import type { Table } from "./types";

const CALLS: Table = {
  key: "calls", title: "Calls",
  columns: [col("started_at", "Date and time", "datetime"), col("duration_seconds", "Length", "duration")],
  rows: [], groups: [], total: null, total_rows: 0, page: 1, page_size: 3,
};
const r1 = { started_at: "2026-11-24T09:05:00", duration_seconds: 10 };
const r2 = { started_at: "2026-11-24T10:05:00", duration_seconds: 20 };
const r3 = { started_at: "2026-11-24T11:05:00", duration_seconds: 222 };

it("shows each group as its own row group, with its subtotal where it ends", () => {
  render(<ReportTable table={{ ...CALLS, rows: [r1, r2, r3], total_rows: 5, groups: [
    { label: "Billing", start: 0, count: 1, continued: true, subtotal: { started_at: "Subtotal: 3 calls", duration_seconds: 30 } },
    { label: "Support", start: 1, count: 2, continued: false, subtotal: null }] }} zone="UTC" />);
  const groups = screen.getAllByRole("rowgroup").slice(1); // after the head
  expect(groups).toHaveLength(2);
  expect(groups[0]).toHaveAccessibleName("Billing");
  expect(within(groups[0]!).getByRole("rowheader", { name: "Billing (continued)" })).toHaveAttribute("scope", "rowgroup");
  expect(within(groups[0]!).getByRole("rowheader", { name: "Billing (continued)" })).toHaveAttribute("colspan", "2");
  expect(within(groups[0]!).getAllByRole("row").at(-1)).toHaveTextContent("Subtotal: 3 calls0:30");
  expect(within(groups[1]!).getByRole("rowheader", { name: "Support" })).toBeInTheDocument();
  expect(within(groups[1]!).getAllByRole("row")).toHaveLength(3); // the heading and two calls
  expect(within(groups[1]!).queryByText(/Subtotal/)).toBeNull();
});

it("writes a custom report's cells in its formats, totals included", () => {
  render(<ReportTable table={{ ...CALLS, rows: [r3], total_rows: 1, total: { started_at: "Total: 1 call", duration_seconds: 222 } }}
                      zone="UTC" formats={{ date: "yyyy-mm-dd", duration: "seconds" }} />);
  const rows = screen.getAllByRole("row");
  expect(rows[1]).toHaveTextContent("2026-11-24 11:05222");
  expect(rows[2]).toHaveTextContent("Total: 1 call222");
});

it("a table without groups is one body, as before", () => {
  render(<ReportTable table={{ ...CALLS, rows: [r1, r2], total_rows: 2 }} zone="UTC" />);
  expect(screen.getAllByRole("rowgroup")).toHaveLength(2);
  expect(screen.queryByRole("rowheader", { name: /continued/ })).toBeNull();
});
