import * as React from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DEFAULT_DEFINITION, type CustomDefinition } from "../types";
import { makeFields } from "../test-utils";
import { ColumnPicker } from "./ColumnPicker";

function renderPicker(value: CustomDefinition, fields = makeFields()) {
  const onChange = vi.fn<(d: CustomDefinition) => void>();
  const utils = render(<ColumnPicker fields={fields} value={value} onChange={onChange} />);
  return {
    ...utils,
    onChange,
    rerender: (next: CustomDefinition) => utils.rerender(<ColumnPicker fields={fields} value={next} onChange={onChange} />),
  };
}

const rows = () => within(screen.getByRole("list", { name: "Columns" })).getAllByRole("listitem");

describe("ColumnPicker", () => {
  it("moves a column by keyboard, keeps focus on the button and says where it went", async () => {
    const user = userEvent.setup();
    const { onChange, rerender } = renderPicker(DEFAULT_DEFINITION); // Date and time, Caller name, Outcome, Length
    screen.getByRole("button", { name: "Move Caller name down" }).focus();
    await user.keyboard("{Enter}");
    rerender(onChange.mock.lastCall![0]);
    expect(rows()[2]).toHaveTextContent("Caller name");
    expect(screen.getByRole("button", { name: "Move Caller name down" })).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent("Caller name moved to 3 of 4");
    expect(screen.getByRole("button", { name: "Move Date and time up" })).toBeDisabled();
  });

  it("moves focus to the other way when a move reaches the end", async () => {
    const user = userEvent.setup();
    const { onChange, rerender } = renderPicker(DEFAULT_DEFINITION);
    screen.getByRole("button", { name: "Move Outcome down" }).focus();
    await user.keyboard("{Enter}");
    rerender(onChange.mock.lastCall![0]);
    expect(rows()[3]).toHaveTextContent("Outcome");
    expect(screen.getByRole("button", { name: "Move Outcome down" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move Outcome up" })).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent("Outcome moved to 4 of 4");
  });

  it("after a remove, focuses the next row's Remove, or the previous row's at the end", async () => {
    const user = userEvent.setup();
    const { onChange, rerender } = renderPicker(DEFAULT_DEFINITION);
    await user.click(screen.getByRole("button", { name: "Remove Caller name" }));
    const next = onChange.mock.lastCall![0];
    expect(next.columns.map((c) => c.field)).toEqual(["started_at", "disposition", "duration_seconds"]);
    rerender(next);
    expect(screen.getByRole("button", { name: "Remove Outcome" })).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent("Caller name removed");

    await user.click(screen.getByRole("button", { name: "Remove Length" }));
    rerender(onChange.mock.lastCall![0]);
    expect(screen.getByRole("button", { name: "Remove Outcome" })).toHaveFocus();
  });

  it("names each column's label field and caps it at 60 characters", async () => {
    renderPicker(DEFAULT_DEFINITION);
    const input = screen.getByRole("textbox", { name: "Name for Caller name" });
    expect(input).toHaveAttribute("placeholder", "Caller name");
    expect(input).toHaveAttribute("maxLength", "60");
  });

  it("can't take more than 60 characters when the value follows the typing", async () => {
    function Live() {
      const [value, setValue] = React.useState(DEFAULT_DEFINITION);
      return <ColumnPicker fields={makeFields()} value={value} onChange={setValue} />;
    }
    render(<Live />);
    const input = screen.getByRole("textbox", { name: "Name for Caller name" });
    await userEvent.type(input, "x".repeat(70));
    expect((input as HTMLInputElement).value).toHaveLength(60);
  });

  it("says inline when a name holds a control character", () => {
    renderPicker({ ...DEFAULT_DEFINITION, columns: [{ field: "caller_name", label: "a\tb" }, { field: "started_at", label: null }] });
    const input = screen.getByRole("textbox", { name: "Name for Caller name" });
    expect(input).toHaveAttribute("aria-invalid", "true");
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Take the control characters out of the column name.");
    expect(input.getAttribute("aria-describedby")).toBe(alert.id);
    expect(screen.getByRole("textbox", { name: "Name for Date and time" })).not.toHaveAttribute("aria-invalid");
  });

  it("offers only fields not yet chosen, and adds the one picked", async () => {
    const user = userEvent.setup();
    const { onChange } = renderPicker(DEFAULT_DEFINITION);
    const add = screen.getByRole("combobox", { name: "Add a column" });
    expect(within(add).queryByRole("option", { name: "Caller name" })).toBeNull();
    expect(within(add).getByRole("option", { name: "Department" })).toBeInTheDocument();
    await user.selectOptions(add, "department");
    expect(onChange.mock.lastCall![0].columns.at(-1)).toEqual({ field: "department", label: null });
    expect(add).toHaveValue("");
  });

  it("offers only fields not yet chosen, and stops at 30", () => {
    // f0…f29 aren't catalogue fields (a field the viewer may no longer use): each shows by its key, without a crash.
    renderPicker({ ...DEFAULT_DEFINITION, columns: Array.from({ length: 30 }, (_, i) => ({ field: `f${i}`, label: null })) });
    const add = screen.getByRole("combobox", { name: "Add a column" });
    expect(add).toBeDisabled();
    const note = screen.getByText("You've chosen 30 columns, the most a report can have.");
    expect(add.getAttribute("aria-describedby")).toBe(note.id);
    expect(screen.getByRole("button", { name: "Remove f0" })).toBeEnabled();
  });

  it("keeps focus when the last field is added, and says why there's nothing more", async () => {
    const user = userEvent.setup();
    const fields = makeFields().slice(0, 2);
    function Live() {
      const [value, setValue] = React.useState<CustomDefinition>({ ...DEFAULT_DEFINITION, columns: [{ field: "started_at", label: null }] });
      return <ColumnPicker fields={fields} value={value} onChange={setValue} />;
    }
    render(<Live />);
    const add = screen.getByRole("combobox", { name: "Add a column" });
    expect(screen.queryByText("Every column is already in the report.")).toBeNull();
    await user.selectOptions(add, "caller_id");
    expect(add).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "Name for Caller number" })).toHaveFocus();
    expect(add).toHaveAccessibleDescription("Every column is already in the report.");
  });

  it("gives each field name a flexible width", () => {
    renderPicker(DEFAULT_DEFINITION);
    const name = within(rows()[1]!).getByText("Caller name");
    expect(name.className).not.toMatch(/(^|s)w-d|truncate/);
  });

  it("gives the name its own line in the narrow desktop form, so it shows about 20 characters", () => {
    // From lg the form is a 24rem column beside the preview: the name and its field fill the row, and the buttons wrap
    // below, as on a phone. Between sm and lg the form is full width and all three share one line.
    renderPicker(DEFAULT_DEFINITION);
    const field = within(rows()[1]!).getByRole("textbox", { name: "Name for Caller name" });
    expect(field.closest(".sm\\:basis-0")).toHaveClass("basis-full", "lg:basis-full");
  });

  it("won't remove the last column", () => {
    renderPicker({ ...DEFAULT_DEFINITION, columns: [{ field: "started_at", label: null }] });
    expect(screen.getByRole("button", { name: "Remove Date and time" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move Date and time up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move Date and time down" })).toBeDisabled();
  });
});
