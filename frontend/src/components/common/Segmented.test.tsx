import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Segmented } from "./Segmented";

const choices = [
  { value: "a", label: "Alpha" },
  { value: "b", label: "Beta" },
  { value: "c", label: "Gamma", disabled: true },
];

function Harness({ onChange = () => {} }: { onChange?: (v: string) => void }) {
  const [value, setValue] = useState("a");
  return (
    <Segmented
      name="letters"
      legend="Letters"
      choices={choices}
      value={value}
      onChange={(v) => {
        setValue(v);
        onChange(v);
      }}
    />
  );
}

describe("Segmented", () => {
  it("is one radiogroup named by its legend", () => {
    render(<Harness />);
    expect(screen.getByRole("radiogroup", { name: "Letters" })).toBeInTheDocument();
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(screen.getByRole("radio", { name: "Alpha" })).toBeChecked();
  });

  it("calls onChange with the value when clicked", async () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    await userEvent.click(screen.getByText("Beta"));
    expect(onChange).toHaveBeenCalledWith("b");
    expect(screen.getByRole("radio", { name: "Beta" })).toBeChecked();
  });

  it("moves the choice with the arrow keys, skipping a disabled one", async () => {
    render(<Harness />);
    screen.getByRole("radio", { name: "Alpha" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("radio", { name: "Beta" })).toBeChecked();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("radio", { name: "Alpha" })).toBeChecked();
  });

  it("can't pick a disabled choice", async () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    const gamma = screen.getByRole("radio", { name: "Gamma" });
    expect(gamma).toBeDisabled();
    expect(gamma).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(screen.getByText("Gamma"));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("says why inside the group, as its description", () => {
    render(<Segmented name="n" legend="Letters" choices={choices} value="a" onChange={() => {}} description="Gamma needs more." />);
    const group = screen.getByRole("radiogroup", { name: "Letters" });
    expect(group).toHaveAccessibleDescription("Gamma needs more.");
    expect(group).toContainElement(screen.getByText("Gamma needs more."));
  });

  it("has no description unless given one", () => {
    render(<Harness />);
    expect(screen.getByRole("radiogroup", { name: "Letters" })).not.toHaveAttribute("aria-describedby");
  });

  it("lets long labels wrap on a phone instead of being cut off", () => {
    render(<Harness />);
    const label = screen.getByText("Beta").closest("label")!;
    expect(label).toHaveClass("whitespace-normal", "sm:whitespace-nowrap", "min-w-0");
    expect(label).not.toHaveClass("whitespace-nowrap");
  });
});
