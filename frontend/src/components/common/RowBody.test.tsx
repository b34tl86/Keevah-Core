import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { RowBody } from "./RowBody";

describe("RowBody", () => {
  it("lets the primary line pick its own direction", () => {
    render(<RowBody primary="محمد" />);
    expect(screen.getByText("محمد")).toHaveAttribute("dir", "auto");
  });
});
