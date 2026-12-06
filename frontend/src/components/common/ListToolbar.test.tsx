import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { useListControls } from "@/hooks/use-list-controls";
import { ListToolbar } from "./ListToolbar";
import { SortHeader } from "./SortHeader";

const ROWS = ["Ali", "Bea", "Cy", "Dee", "Eve"].map((name, i) => ({ name, odd: i % 2 === 1 }));
const filters = {
  odd: { label: "Position", options: [{ value: "odd", label: "Odd ones", test: (r: { odd: boolean }) => r.odd }] },
};

function Harness() {
  const controls = useListControls({
    rows: ROWS,
    searchText: (r) => r.name,
    sorters: { name: (r) => r.name },
    initialSort: { key: "name", direction: "asc" },
    labels: { name: "Name" },
    filters,
  });
  return (
    <div>
      <ListToolbar controls={controls} searchLabel="Find people" />
      <div role="table">
        <SortHeader label="Name" sortKey="name" controls={controls} inForm />
      </div>
      <ul>
        {controls.visible.map((r) => (
          <li key={r.name}>{r.name}</li>
        ))}
      </ul>
    </div>
  );
}

describe("ListToolbar", () => {
  it("shows the count only while filtering, and Clear resets", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.queryByText(/Showing/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Clear" })).toBeNull();

    await user.click(screen.getByRole("button", { name: /Filter/ }));
    await user.click(screen.getByRole("checkbox", { name: "Odd ones" }));
    expect(screen.getByText("Showing 2 of 5")).toBeInTheDocument();

    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.queryByText(/Showing/)).toBeNull();
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
  });

  it("narrows as you type", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.type(screen.getByRole("searchbox", { name: "Find people" }), "ee");
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Dee"]);
    expect(screen.getByText("Showing 1 of 5")).toBeInTheDocument();
  });
});

describe("SortHeader", () => {
  it("carries aria-sort, flips on click and announces it", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const head = screen.getByRole("columnheader");
    expect(head).toHaveAttribute("aria-sort", "ascending");
    await user.click(screen.getByRole("button", { name: "Name" }));
    expect(head).toHaveAttribute("aria-sort", "descending");
    expect(screen.getByText("Sorted by Name, Z to A")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")[0]).toHaveTextContent("Eve");
  });
});
