import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { LineChart } from "./LineChart";

const DAYS = { title: "Calls by day", points: [{ label: "18 Nov 2026", value: 3 }, { label: "19 Nov 2026", value: 0 }] };

it("draws a picture with a name, and gives the numbers as a table", async () => {
  render(<LineChart groupName="Day" chart={DAYS} />);
  expect(screen.getByRole("img", { name: "Calls by day" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Calls by day" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Show as a table" }));
  expect(screen.getAllByRole("row").map((r) => r.textContent)).toEqual(["DayCalls", "18 Nov 20263", "19 Nov 20260"]);
  expect(screen.getByRole("button", { name: "Hide the table" })).toHaveAttribute("aria-expanded", "true");
});

it("the line is the first series' colour, on the 1-2-5 scale", () => {
  const { container } = render(<LineChart groupName="Day" chart={DAYS} />);
  expect(container.querySelector("polyline")).toHaveAttribute("stroke", "var(--series-1)");
  // chartScale(3): 0, 1, 2, 3
  expect([...container.querySelectorAll("svg text")].map((t) => t.textContent).slice(0, 4)).toEqual(["0", "1", "2", "3"]);
});

it("names the nearest point under the pointer", () => {
  render(<LineChart groupName="Day" chart={DAYS} />);
  const svg = screen.getByRole("img", { name: "Calls by day" });
  svg.getBoundingClientRect = () => ({ left: 0, width: 640, top: 0, height: 200, right: 640, bottom: 200, x: 0, y: 0, toJSON: () => ({}) });
  fireEvent.pointerMove(svg, { clientX: 630, clientY: 50 });
  expect(screen.getByRole("tooltip")).toHaveTextContent("19 Nov 2026: 0 calls");
  fireEvent.pointerMove(svg, { clientX: 40, clientY: 50 });
  expect(screen.getByRole("tooltip")).toHaveTextContent("18 Nov 2026: 3 calls");
  fireEvent.pointerLeave(svg);
  expect(screen.queryByRole("tooltip")).toBeNull();
});

it("says so when there are no points", () => {
  render(<LineChart groupName="Day" chart={{ title: "Calls by day", points: [] }} />);
  expect(screen.getByText("No calls in these dates.")).toBeInTheDocument();
  expect(screen.queryByRole("img")).toBeNull();
});
