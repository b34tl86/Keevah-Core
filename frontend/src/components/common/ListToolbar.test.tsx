import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { resetWidth, setWidth } from "@/test/width";
import { useListControls } from "@/hooks/use-list-controls";
import { ListToolbar } from "./ListToolbar";
import { SortHeader } from "./SortHeader";

const ROWS = ["Ali", "Bea", "Cy", "Dee", "Eve"].map((name, i) => ({ name, odd: i % 2 === 1 }));
const filters = {
  odd: { label: "Position", options: [{ value: "odd", label: "Odd ones", test: (r: { odd: boolean }) => r.odd }] },
};

function Harness({ storageKey }: { storageKey?: string } = {}) {
  const controls = useListControls({
    rows: ROWS,
    searchText: (r) => r.name,
    sorters: { name: (r) => r.name },
    initialSort: { key: "name", direction: "asc" },
    labels: { name: "Name" },
    filters,
    storageKey,
  });
  return (
    <div>
      <ListToolbar controls={controls} searchLabel="Find people" noun="people" />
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

  it("counts only the kept filter values that match an option now", async () => {
    window.sessionStorage.setItem("k", JSON.stringify({ query: "", sort: { key: "name", direction: "asc" }, chosen: { odd: ["gone"] } }));
    render(<Harness storageKey="k" />);
    expect(screen.getByRole("button", { name: "Filter" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear" })).toBeNull();
  });

  it("does not submit a form on Enter in the find box", async () => {
    const user = userEvent.setup();
    let submitted = 0;
    function InForm() {
      const controls = useListControls({
        rows: ROWS,
        searchText: (r) => r.name,
        sorters: { name: (r) => r.name },
        initialSort: { key: "name", direction: "asc" },
      });
      return (
        <form onSubmit={(e) => { e.preventDefault(); submitted++; }}>
          <ListToolbar controls={controls} searchLabel="Find people" noun="people" />
          <button type="submit">Save</button>
        </form>
      );
    }
    render(<InForm />);
    await user.type(screen.getByRole("searchbox", { name: "Find people" }), "ee{Enter}");
    expect(submitted).toBe(0);
  });

  it("gives the find box, Filter, Clear and the filter checkboxes 44px targets on phones", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.getByRole("searchbox", { name: "Find people" }).className).toContain("min-h-11");
    const filter = screen.getByRole("button", { name: /Filter/ });
    expect(filter.className).toContain("min-h-11");
    await user.click(filter);
    const box = screen.getByRole("checkbox", { name: "Odd ones" });
    expect(box.closest("label")?.className).toContain("min-h-11");
    await user.click(box);
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Clear" }).className).toContain("min-h-11");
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

  it("is a 44px target on phones", () => {
    render(<Harness />);
    expect(screen.getByRole("button", { name: "Name" }).className).toContain("min-h-11");
  });
});

describe("ListToolbar on phones", () => {
  afterEach(resetWidth);

  function Spy({ onSet }: { onSet?: (f: string, v: string[]) => void }) {
    const controls = useListControls({
      rows: ROWS,
      searchText: (r) => r.name,
      sorters: { name: (r) => r.name },
      initialSort: { key: "name", direction: "asc" },
      filters: { role: { label: "Role", options: [{ value: "Owner", label: "Owner", test: () => true }, { value: "Admin", label: "Admin", test: () => true }] } },
      storageKey: undefined,
    });
    return (
      <ListToolbar
        noun="members"
        searchLabel="Find a member"
        controls={{ ...controls, setFilter: (f, v) => { onSet?.(f, v); controls.setFilter(f, v); } }}
      />
    );
  }

  it("counts the active filters and shows a chip for each", async () => {
    setWidth(375);
    const user = userEvent.setup();
    render(<Spy />);
    await user.click(screen.getByRole("button", { name: "Filter" }));
    await user.click(await screen.findByRole("checkbox", { name: "Owner" }));
    await user.click(screen.getByRole("button", { name: "Show members" }));
    expect(screen.getByRole("button", { name: "Filter (1)" })).toBeInTheDocument();
    expect(screen.getByText("Role:")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Active filters" })).toHaveTextContent("Role: Owner");
  });

  it("removes a filter from its chip", async () => {
    setWidth(375);
    const user = userEvent.setup();
    const onSet = vi.fn();
    render(<Spy onSet={onSet} />);
    await user.click(screen.getByRole("button", { name: "Filter" }));
    await user.click(await screen.findByRole("checkbox", { name: "Owner" }));
    await user.click(screen.getByRole("button", { name: "Show members" }));
    await user.click(screen.getByRole("button", { name: "Remove filter: Role" }));
    expect(onSet).toHaveBeenLastCalledWith("role", []);
    expect(screen.getByRole("button", { name: "Filter" })).toBeInTheDocument();
  });

  it("opens a sheet titled for the noun, with the options as checkboxes", async () => {
    setWidth(375);
    const user = userEvent.setup();
    render(<Spy />);
    await user.click(screen.getByRole("button", { name: "Filter" }));
    expect(await screen.findByRole("dialog", { name: "Filter members" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Owner" })).not.toBeChecked();
    await user.click(screen.getByRole("checkbox", { name: "Owner" }));
    expect(screen.getByRole("checkbox", { name: "Owner" })).toBeChecked();
  });

  it("keeps the popover, with no chips, from 768 px up", async () => {
    setWidth(1024);
    const user = userEvent.setup();
    render(<Spy />);
    await user.click(screen.getByRole("button", { name: "Filter" }));
    expect(screen.queryByRole("dialog", { name: "Filter members" })).toBeNull();
    await user.click(screen.getByRole("checkbox", { name: "Owner" }));
    expect(screen.queryByRole("list", { name: "Active filters" })).toBeNull();
    expect(screen.getByRole("button", { name: "Filter (1)" })).toBeInTheDocument();
  });
});
