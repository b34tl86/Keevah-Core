import { screen, within } from "@testing-library/react";
import { renderPage } from "@/test/render";
import { HeatmapGrid } from "./HeatmapGrid";
import { makeReportResult } from "./test-utils";

const heatmap = makeReportResult().heatmap!;
it("names the busiest slot, and its key counts calls in one hour slot, not a rate", () => {
  renderPage(<HeatmapGrid heatmap={heatmap} />);
  expect(screen.getByText("Busiest: Mon at 10:00, 10 calls.")).toBeInTheDocument();
  expect(screen.getByText("up to 10 calls in one hour slot")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Peak hours" })).toBeInTheDocument();
});
it("shades each hour against the busiest, names it, and has a table", () => {
  renderPage(<HeatmapGrid heatmap={heatmap} />);
  expect(screen.getByText("Busiest: Mon at 10:00, 10 calls.")).toBeInTheDocument();
  expect(screen.getByTitle("Mon 10:00: 10 calls")).toHaveClass("bg-heat-5");
  expect(screen.getByTitle("Mon 09:00: 4 calls")).toHaveClass("bg-heat-2");
  expect(screen.getByTitle("Mon 11:00: 2 calls")).toHaveClass("bg-heat-1");
  expect(screen.getByTitle("Sun 09:00: 0 calls")).toHaveClass("bg-heat-0");
  const table = screen.getByRole("table", { name: "Peak hours" });
  expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Day", "09:00", "10:00", "11:00"]);
  const monday = within(table).getByRole("rowheader", { name: "Mon" }).closest("tr")!;
  expect(within(monday).getAllByRole("cell").map((c) => c.textContent)).toEqual(["4", "10", "2"]);
});
it("says so when there are no calls, with no grid or table", () => {
  renderPage(<HeatmapGrid heatmap={{ ...heatmap, values: heatmap.values.map((row) => row.map(() => 0)) }} />);
  expect(screen.getByText("No calls in these dates.")).toBeInTheDocument();
  expect(screen.queryByRole("img")).not.toBeInTheDocument();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});
