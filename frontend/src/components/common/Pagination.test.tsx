import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { resetWidth, setWidth } from "@/test/width";
import { Pagination } from "./Pagination";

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
