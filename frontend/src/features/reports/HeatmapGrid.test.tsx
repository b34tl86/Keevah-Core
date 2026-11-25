import { render, screen } from "@testing-library/react";
import { HeatmapGrid } from "./HeatmapGrid";
import { makeReportResult } from "./test-utils";

it("names the busiest slot, and its key counts calls in one hour slot, not a rate", () => {
  render(<HeatmapGrid heatmap={makeReportResult().heatmap!} />);
  expect(screen.getByText("Busiest: Mon at 10:00, 10 calls.")).toBeInTheDocument();
  expect(screen.getByText("up to 10 calls in one hour slot")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Peak hours" })).toBeInTheDocument();
});
it("says when there are no calls, and draws no grid", () => {
  render(<HeatmapGrid heatmap={{ title: "Peak hours", rows: ["Mon"], columns: ["09:00"], values: [[0]] }} />);
  expect(screen.getByText("No calls in these dates.")).toBeInTheDocument();
  expect(screen.queryByRole("img")).not.toBeInTheDocument();
});
