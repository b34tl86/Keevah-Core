import { screen, within } from "@testing-library/react";
import { renderPage } from "@/test/render";
import { seriesColor } from "./format";
import { StackedBarsChart } from "./StackedBarsChart";
import { makeReportResult } from "./test-utils";

it("draws the outcomes and gives the same numbers as a table", async () => {
  const { user } = renderPage(<StackedBarsChart bars={makeReportResult().bars!} />);
  expect(screen.getByRole("img", { name: "Outcomes by department" })).toBeInTheDocument();
  expect(within(screen.getByRole("list", { name: "Legend" })).getAllByRole("listitem").map((li) => li.textContent))
    .toEqual(["Answered by Keeva", "Put through", "Message taken", "Abandoned", "Blocked"]);
  const table = screen.getByRole("table", { name: "Outcomes by department" });
  expect(table).toHaveClass("sr-only");
  expect(within(table).getAllByRole("columnheader").map((h) => h.textContent))
    .toEqual(["Department", "Answered by Keeva", "Put through", "Message taken", "Abandoned", "Blocked", "Total"]);
  const sales = within(table).getByRole("rowheader", { name: "Sales" }).closest("tr")!;
  expect(within(sales).getAllByRole("cell").map((c) => c.textContent)).toEqual(["20", "25", "5", "4", "0", "54"]);
  await user.click(screen.getByRole("button", { name: "Show as a table" }));
  expect(screen.getByRole("button", { name: "Hide the table" })).toHaveAttribute("aria-expanded", "true");
  expect(table).not.toHaveClass("sr-only");
});
it("parts neighbouring segments with a line of the card's colour, so colour isn't all that tells them apart", () => {
  renderPage(<StackedBarsChart bars={makeReportResult().bars!} />);
  const sales = ["Answered by Keeva: 20", "Put through: 25", "Message taken: 5", "Abandoned: 4"].map((s) => screen.getByTitle(`Sales, ${s}`));
  expect(sales[0]!.parentElement!.children).toHaveLength(4); // Blocked is 0: no segment
  for (const segment of sales) expect(segment).toHaveClass("border-l", "border-card", "first:border-l-0");
  expect(sales[0]).toBe(sales[0]!.parentElement!.firstElementChild);
});
it("names each segment's count grouped as its total and the table are", () => {
  const bars = makeReportResult().bars!;
  renderPage(<StackedBarsChart bars={{ ...bars, rows: [{ label: "Sales", values: [1200, 25, 5, 4, 0], total: 1234 }] }} />);
  expect(screen.getByTitle("Sales, Answered by Keeva: 1,200")).toBeInTheDocument();
  expect(screen.getAllByText("1,234")).toHaveLength(2); // beside the bar and in the table
});
it("colours each series from the validated series tokens", () => {
  expect([seriesColor(0), seriesColor(7), seriesColor(8)]).toEqual(["var(--series-1)", "var(--series-8)", "var(--series-1)"]);
});
it("says so when there are no bars (tries missed, nobody put through), with no empty chart or table", () => {
  const bars = { title: "Put through by department", series: [{ key: "warm", label: "Warm" }, { key: "cold", label: "Cold" }], rows: [] };
  renderPage(<StackedBarsChart bars={bars} empty="Nobody was put through in these dates." />);
  expect(screen.getByRole("heading", { name: "Put through by department" })).toBeInTheDocument();
  expect(screen.getByText("Nobody was put through in these dates.")).toBeInTheDocument();
  expect(screen.queryByRole("img")).not.toBeInTheDocument();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
  expect(screen.queryByRole("list", { name: "Legend" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Show as a table" })).not.toBeInTheDocument();
});
it("has a plain empty message of its own", () => {
  renderPage(<StackedBarsChart bars={{ ...makeReportResult().bars!, rows: [] }} />);
  expect(screen.getByText("No calls in these dates.")).toBeInTheDocument();
});
