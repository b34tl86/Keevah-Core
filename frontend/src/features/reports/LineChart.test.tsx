import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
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

/** Each drawn label's extent along the bottom, as the chart measures it (6.5 a character, centred on its x). */
function bottomLabels(container: HTMLElement) {
  return [...container.querySelectorAll("svg text")]
    .filter((t) => t.getAttribute("text-anchor") === "middle")
    .map((t) => {
      const x = Number(t.getAttribute("x")), w = 6.5 * t.textContent!.length;
      return { text: t.textContent!, from: x - w / 2, to: x + w / 2 };
    });
}

it("keeps every label inside the picture, and apart", () => {
  const { container } = render(<LineChart groupName="Day" chart={DAYS} />);
  const labels = bottomLabels(container);
  expect(labels.map((l) => l.text)).toEqual(["18 Nov 2026", "19 Nov 2026"]);
  for (const l of labels) expect([l.from >= 0, l.to <= 640]).toEqual([true, true]);
});

it("thins long week labels so none overlap", () => {
  const weeks = Array.from({ length: 10 }, (_, i) => ({ label: `Week of ${i + 1} Nov 2026`, value: i }));
  const { container } = render(<LineChart groupName="Week" chart={{ title: "Calls by week", points: weeks }} />);
  const labels = bottomLabels(container);
  expect(labels.length).toBeGreaterThan(1);
  expect(labels.length).toBeLessThan(10);
  expect(labels[0]!.text).toBe("Week of 1 Nov 2026");
  for (const l of labels) expect([l.from >= 0, l.to <= 640]).toEqual([true, true]);
  for (let i = 1; i < labels.length; i++) expect(labels[i]!.from).toBeGreaterThanOrEqual(labels[i - 1]!.to);
});

it("draws at most 12 labels however short", () => {
  const hours = Array.from({ length: 48 }, (_, i) => ({ label: String(i % 24), value: 1 }));
  const { container } = render(<LineChart groupName="Hour" chart={{ title: "Calls by hour", points: hours }} />);
  expect(bottomLabels(container).length).toBeLessThanOrEqual(12);
});

describe("on a narrow screen", () => {
  /** The chart's box measures `width` px, as a phone's card does. */
  function measuring(width: number) {
    return vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(width);
  }
  afterEach(() => vi.restoreAllMocks());

  it("draws at the box's own width, so its 11px labels stay 11px", () => {
    measuring(300);
    const { container } = render(<LineChart groupName="Day" chart={DAYS} />);
    expect(container.querySelector("svg")).toHaveAttribute("viewBox", "0 0 300 200");
    expect(container.querySelector("svg text")).toHaveClass("text-[11px]");
  });

  it("keeps long week labels inside the picture and apart", () => {
    measuring(256); // a 320px phone's card, less its padding
    const weeks = Array.from({ length: 10 }, (_, i) => ({ label: `Week of ${i + 10} Nov 2026`, value: i }));
    const { container } = render(<LineChart groupName="Week" chart={{ title: "Calls by week", points: weeks }} />);
    const labels = bottomLabels(container);
    expect(labels.length).toBeGreaterThanOrEqual(1);
    for (const l of labels) expect([l.from >= 0, l.to <= 256]).toEqual([true, true]);
    for (let i = 1; i < labels.length; i++) expect(labels[i]!.from).toBeGreaterThanOrEqual(labels[i - 1]!.to);
  });

  it("draws at 640 wide until the box can be measured", () => {
    measuring(0);
    const { container } = render(<LineChart groupName="Day" chart={DAYS} />);
    expect(container.querySelector("svg")).toHaveAttribute("viewBox", "0 0 640 200");
  });
});
