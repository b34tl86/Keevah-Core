import type { UseQueryResult } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { ReportBody } from "./ReportBody";
import { col, makeReportResult } from "./test-utils";
import type { ReportResult, Table } from "./types";

const view = { page: 1, sort: null, desc: true };
const loaded = (data: ReportResult) => ({ isPending: false, isError: false, isPlaceholderData: false, data }) as UseQueryResult<ReportResult>;
const body = (data: ReportResult) =>
  render(<ReportBody reportKey="custom" query={loaded(data)} view={view} onSort={() => {}} onPageChange={() => {}} canDownload />);

const SUMMARY: Table = {
  key: "summary", title: "Summary", columns: [col("group", "Day", "text"), col("calls", "Calls", "int")],
  rows: [{ group: "18 Nov 2026", calls: 3 }, { group: "19 Nov 2026", calls: 0 }], groups: [], total: null,
  total_rows: 2, page: 1, page_size: 2,
};
const custom = (overrides: Partial<ReportResult> = {}) =>
  makeReportResult({ key: "custom", title: "Custom report", cards: [], bars: null, heatmap: null, tables: [SUMMARY], ...overrides });

it("draws a custom report's line, named by its first column", () => {
  body(custom({ line: { title: "Calls by day", points: [{ label: "18 Nov 2026", value: 3 }, { label: "19 Nov 2026", value: 0 }] } }));
  expect(screen.getByRole("img", { name: "Calls by day" })).toBeInTheDocument();
  const table = screen.getByRole("table", { name: "Calls by day" });
  expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Day", "Calls"]);
});

it("gives the line the charts' full width, as wide as the table below", () => {
  body(custom({ line: { title: "Calls by day", points: [{ label: "18 Nov 2026", value: 3 }] } }));
  // The charts' grid has two columns on a wide screen; the line is the only chart, so it spans both.
  const chart = screen.getByRole("region", { name: "Calls by day" });
  expect(chart.parentElement).toHaveClass("xl:grid-cols-2");
  expect(chart).toHaveClass("xl:col-span-2");
});

it("prints on the report's own paper", () => {
  body(custom({ page: { orientation: "portrait", paper: "letter" } }));
  expect([...document.querySelectorAll("style")].map((s) => s.textContent))
    .toContain("@media print { @page { size: Letter portrait; margin: 12mm } }");
});

it("says why downloads stop at 5,000 rows when the report includes summaries", () => {
  const table = { ...SUMMARY, total_rows: 6000 };
  body(custom({ tables: [table], download_limit: 5000, truncated: true }));
  expect(screen.getByText("Downloads of this report stop at 5,000 rows because it includes summaries. Narrow the dates or filters to get every row."))
    .toBeInTheDocument();
  expect(screen.queryByText(/100,000/)).toBeNull();
});

it("under the limit, says nothing about it", () => {
  body(custom({ download_limit: 5000 }));
  expect(screen.queryByText(/Downloads of this report stop/)).toBeNull();
  expect(screen.queryByText(/100,000/)).toBeNull();
});
