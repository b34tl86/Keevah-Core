import { screen, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { withCaps } from "@/test/caps";
import { makeMe, renderPage } from "@/test/render";
import type { Me } from "@/types/api";
import { DEFAULT_DEFINITION, type CustomDefinition, type FieldInfo } from "../types";
import { FIELDS_WITHOUT_SUMMARIES, makeFields } from "../test-utils";
import { BuilderForm } from "./BuilderForm";

function renderForm(value: CustomDefinition, { fields = makeFields(), me = makeMe("manager") }: { fields?: FieldInfo[]; me?: Me } = {}) {
  const onChange = vi.fn<(d: CustomDefinition) => void>();
  function Live() {
    const [d, setD] = useState(value);
    return <BuilderForm fields={fields} value={d} onChange={(next) => { onChange(next); setD(next); }} />;
  }
  return { ...renderPage(<Live />, { me }), onChange };
}

describe("BuilderForm", () => {
  it("gives every choice a name and turns off what needs a group", () => {
    renderForm(DEFAULT_DEFINITION);
    for (const name of ["Layout", "Orientation", "Paper", "Dates", "Lengths", "Order"]) {
      expect(screen.getByRole("radiogroup", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("radio", { name: "Grouped summary" })).toBeDisabled();
    expect(screen.getByRole("radio", { name: "Chart and table" })).toBeDisabled();
    expect(screen.getByRole("radiogroup", { name: "Layout" })).toHaveAccessibleDescription("Choose what to group by first.");
    expect(screen.getByRole("radiogroup", { name: "Order" })).toHaveAccessibleDescription("Choose a column to sort by first.");
    expect(screen.getByRole("combobox", { name: "Group by" })).toHaveValue("none");
    expect(screen.queryByRole("radiogroup", { name: "Chart" })).toBeNull();
    for (const name of ["Columns", "Group and sort", "Layout", "Page", "Formats"]) {
      expect(screen.getByRole("heading", { name, level: 2 })).toBeInTheDocument();
    }
  });

  it("offers only the columns the viewer may use", () => {
    renderForm(DEFAULT_DEFINITION, { fields: FIELDS_WITHOUT_SUMMARIES });
    expect(screen.queryByRole("option", { name: "Summary" })).toBeNull();
  });

  it("groups, then offers a summary and a chart, and keeps a line only for dates", async () => {
    const { user, onChange } = renderForm(DEFAULT_DEFINITION);
    await user.selectOptions(screen.getByRole("combobox", { name: "Group by" }), "day");
    expect(screen.queryByText("Choose what to group by first.")).toBeNull();
    expect(screen.getByRole("radiogroup", { name: "Layout" })).not.toHaveAttribute("aria-describedby");
    await user.click(screen.getByRole("radio", { name: "Chart and table" }));
    const chart = screen.getByRole("radiogroup", { name: "Chart" });
    await user.click(within(chart).getByRole("radio", { name: "Line" }));
    expect(onChange.mock.lastCall![0]).toMatchObject({ group_by: "day", layout: "chart_and_table", chart: "line" });

    await user.selectOptions(screen.getByRole("combobox", { name: "Group by" }), "outcome");
    expect(onChange.mock.lastCall![0]).toMatchObject({ group_by: "outcome", layout: "chart_and_table", chart: "bars" });
    expect(screen.getByRole("radio", { name: "Line" })).toBeDisabled();
    expect(screen.getByRole("radiogroup", { name: "Chart" })).toHaveAccessibleDescription("A line chart needs grouping by date.");

    await user.selectOptions(screen.getByRole("combobox", { name: "Group by" }), "none");
    expect(onChange.mock.lastCall![0]).toMatchObject({ group_by: "none", layout: "table" });
    expect(screen.getByRole("radio", { name: "Table" })).toBeChecked();
  });

  it("lists every group, and caller number only for those who may see calls", () => {
    renderForm(DEFAULT_DEFINITION);
    const names = within(screen.getByRole("combobox", { name: "Group by" })).getAllByRole("option").map((o) => o.textContent);
    expect(names).toEqual(["No grouping", "Date: by hour", "Date: by day", "Date: by week", "Date: by month", "Department",
      "Person", "Caller number", "Outcome"]);
  });

  it("hides grouping by caller number without calls.view", () => {
    renderForm(DEFAULT_DEFINITION, { me: withCaps(makeMe("manager"), { remove: ["calls.view"] }) });
    const group = screen.getByRole("combobox", { name: "Group by" });
    expect(within(group).queryByRole("option", { name: "Caller number" })).toBeNull();
    expect(within(group).getByRole("option", { name: "Outcome" })).toBeInTheDocument();
  });

  it("sorts newest first or by a chosen sortable column, by its name", async () => {
    const { user, onChange } = renderForm({
      ...DEFAULT_DEFINITION,
      columns: [...DEFAULT_DEFINITION.columns, { field: "ai_summary", label: null }].map((c) =>
        c.field === "duration_seconds" ? { ...c, label: "Talk time" } : c),
    });
    const sort = screen.getByRole("combobox", { name: "Sort by" });
    expect(sort).toHaveValue("");
    expect(within(sort).getAllByRole("option").map((o) => o.textContent))
      .toEqual(["Newest first", "Date and time", "Caller name", "Outcome", "Talk time"]); // no Summary: it can't be sorted
    expect(screen.getByRole("radio", { name: "Smallest or earliest first" })).toBeDisabled();

    await user.selectOptions(sort, "duration_seconds");
    expect(screen.queryByText("Choose a column to sort by first.")).toBeNull();
    await user.click(screen.getByRole("radio", { name: "Smallest or earliest first" }));
    expect(onChange.mock.lastCall![0]).toMatchObject({ sort: "duration_seconds", desc: false });

    await user.selectOptions(sort, "");
    expect(onChange.mock.lastCall![0]).toMatchObject({ sort: null, desc: true });
  });

  it("sets the page and the formats", async () => {
    const { user, onChange } = renderForm(DEFAULT_DEFINITION);
    expect(screen.getByRole("radio", { name: "Landscape" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "A4" })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: "Portrait" }));
    await user.click(screen.getByRole("radio", { name: "Letter" }));
    await user.click(screen.getByRole("radio", { name: "2026-11-24" }));
    await user.click(screen.getByRole("radio", { name: "Seconds" }));
    expect(onChange.mock.lastCall![0]).toMatchObject({
      orientation: "portrait", paper: "letter", date_format: "yyyy-mm-dd", duration_format: "seconds",
    });
    for (const name of ["24 Nov 2026", "24/11/2026", "m:ss", "h:mm:ss"]) {
      expect(screen.getByRole("radio", { name })).toBeInTheDocument();
    }
  });
});
