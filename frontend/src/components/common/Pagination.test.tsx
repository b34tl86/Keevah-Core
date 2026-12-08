import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { resetWidth, setWidth } from "@/test/width";
import { FilterSelect, SearchInput } from "@/features/users/table-parts";
import { Pagination } from "./Pagination";
import { RemovableChips } from "./RemovableChips";

describe("Pagination", () => {
  afterEach(resetWidth);

  it("has 44 px Previous and Next buttons on a phone", () => {
    setWidth(375);
    render(<Pagination page={2} pageSize={10} total={50} onPageChange={() => {}} />);
    expect(screen.getByRole("button", { name: "Previous" })).toHaveClass("min-h-11");
    expect(screen.getByRole("button", { name: "Next" })).toHaveClass("min-h-11");
  });

  it("leaves them as they were from 768 px up", () => {
    setWidth(1024);
    render(<Pagination page={2} pageSize={10} total={50} onPageChange={() => {}} />);
    expect(screen.getByRole("button", { name: "Previous" }).className).not.toContain("min-h-11");
    expect(screen.getByRole("button", { name: "Next" }).className).not.toContain("min-h-11");
  });
});

describe("list controls on a phone", () => {
  afterEach(resetWidth);

  it.each([
    [375, true],
    [1024, false],
  ])("at %i px, chips, Clear all, the find box and a filter select have min-h-11: %s", (width, expected) => {
    setWidth(width);
    render(
      <>
        <RemovableChips chips={[{ key: "a", label: "Status", value: "Active" }]} onRemove={() => {}} onClearAll={() => {}} />
        <SearchInput label="Find" value="" onChange={() => {}} />
        <FilterSelect label="Role" value="a" onChange={() => {}} options={[{ value: "a", label: "A" }]} />
      </>,
    );
    const has = (el: HTMLElement) => el.className.includes("min-h-11") || el.className.includes("size-11");
    expect(has(screen.getByRole("button", { name: "Remove filter: Status" }))).toBe(expected);
    expect(has(screen.getByRole("button", { name: "Clear all" }))).toBe(expected);
    expect(has(screen.getByRole("searchbox", { name: "Find" }))).toBe(expected);
    expect(has(screen.getByRole("combobox", { name: "Role" }))).toBe(expected);
  });
});
