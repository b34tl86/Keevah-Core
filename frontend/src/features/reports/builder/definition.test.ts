import { describe, expect, it } from "vitest";
import { DEFAULT_DEFINITION, type CustomDefinition } from "../types";
import { makeFields, makeReportResult } from "../test-utils";
import {
  LABEL_CONTROL,
  addColumn,
  computedPart,
  definitionProblems,
  hasControlCharacters,
  moveColumn,
  presented,
  removeColumn,
  setGroupBy,
  setLabel,
  setSort,
} from "./definition";

const field = (key: string) => makeFields().find((f) => f.key === key)!;

describe("definition", () => {
  it("keeps a definition the server would accept", () => {
    const d = { ...DEFAULT_DEFINITION, group_by: "day" as const, layout: "chart_and_table" as const, chart: "line" as const };
    expect(setGroupBy(d, "department")).toMatchObject({ layout: "chart_and_table", chart: "bars" });
    expect(setGroupBy(d, "none")).toMatchObject({ layout: "table" });
    expect(moveColumn(DEFAULT_DEFINITION, 0, -1)).toBe(DEFAULT_DEFINITION); // nothing above the first
    expect(removeColumn({ ...DEFAULT_DEFINITION, columns: [{ field: "started_at", label: null }] }, 0).columns).toHaveLength(1);
    // The server's wording (report_builder.LABEL_CONTROL), not the plan's.
    expect(definitionProblems({ ...DEFAULT_DEFINITION, columns: [{ field: "caller_name", label: "a\nb" }] }))
      .toEqual([LABEL_CONTROL]);
    expect(LABEL_CONTROL).toBe("Take the control characters out of the column name.");
  });

  it("keeps a date group's line chart, and a summary under another group", () => {
    const d: CustomDefinition = { ...DEFAULT_DEFINITION, group_by: "day", layout: "chart_and_table", chart: "line" };
    expect(setGroupBy(d, "week")).toMatchObject({ group_by: "week", layout: "chart_and_table", chart: "line" });
    const s: CustomDefinition = { ...DEFAULT_DEFINITION, group_by: "outcome", layout: "summary" };
    expect(setGroupBy(s, "person")).toMatchObject({ group_by: "person", layout: "summary" });
    expect(setGroupBy(s, "none")).toMatchObject({ group_by: "none", layout: "table" });
  });

  it("moves, adds and removes columns without touching the original", () => {
    const moved = moveColumn(DEFAULT_DEFINITION, 1, 1);
    expect(moved.columns.map((c) => c.field)).toEqual(["started_at", "disposition", "caller_name", "duration_seconds"]);
    expect(DEFAULT_DEFINITION.columns[1]!.field).toBe("caller_name");
    expect(moveColumn(DEFAULT_DEFINITION, 3, 1)).toBe(DEFAULT_DEFINITION); // nothing below the last
    expect(addColumn(DEFAULT_DEFINITION, field("department")).columns.at(-1)).toEqual({ field: "department", label: null });
    expect(addColumn(DEFAULT_DEFINITION, field("caller_name"))).toBe(DEFAULT_DEFINITION); // each column once
    const full = { ...DEFAULT_DEFINITION, columns: Array.from({ length: 30 }, (_, i) => ({ field: `f${i}`, label: null })) };
    expect(addColumn(full, field("department"))).toBe(full);
    expect(removeColumn(DEFAULT_DEFINITION, 1).columns.map((c) => c.field)).toEqual(["started_at", "disposition", "duration_seconds"]);
  });

  it("drops the sort when its column goes, so the server never sees a sort it would refuse", () => {
    const d = setSort(DEFAULT_DEFINITION, "duration_seconds");
    expect(d.sort).toBe("duration_seconds");
    expect(removeColumn(d, 3)).toMatchObject({ sort: null, desc: true });
    expect(removeColumn(d, 0).sort).toBe("duration_seconds");
    expect(setSort({ ...d, desc: false }, null)).toMatchObject({ sort: null, desc: true }); // newest first
  });

  it("stores an empty name as none", () => {
    expect(setLabel(DEFAULT_DEFINITION, 1, "Who").columns[1]!.label).toBe("Who");
    expect(setLabel(DEFAULT_DEFINITION, 1, "").columns[1]!.label).toBeNull();
  });

  it("refuses what the server's has_control_characters refuses, and nothing else", () => {
    for (const bad of ["a\tb", "a\u0000", "a\u200db", "a\u200eb", "a\u2028b", "a\u2029b", "a\u007f"]) {
      expect(hasControlCharacters(bad)).toBe(true);
    }
    for (const good of ["Caller", "Länge", "اسم المتصل", "x — y", "a b"]) {
      expect(hasControlCharacters(good)).toBe(false);
    }
    expect(definitionProblems(DEFAULT_DEFINITION)).toEqual([]);
    expect(definitionProblems({
      ...DEFAULT_DEFINITION,
      columns: [{ field: "caller_name", label: "a\nb" }, { field: "started_at", label: "c\td" }],
    })).toEqual([LABEL_CONTROL]); // said once
  });

  it("asks the preview only for what changes the figures", () => {
    const d: CustomDefinition = {
      ...DEFAULT_DEFINITION, columns: [{ field: "caller_name", label: "Who" }, { field: "started_at", label: null }],
      orientation: "portrait", paper: "letter", date_format: "yyyy-mm-dd", duration_format: "seconds",
    };
    expect(computedPart(d)).toEqual({
      ...DEFAULT_DEFINITION, columns: [{ field: "caller_name", label: null }, { field: "started_at", label: null }],
    });
    // Grouped by date, the server writes the date format into the group names.
    expect(computedPart({ ...d, group_by: "week" }).date_format).toBe("yyyy-mm-dd");
  });

  it("lays the names, page and formats over the preview's answer", () => {
    const result = makeReportResult({
      tables: [{ key: "calls", title: "Calls", rows: [], total: null, total_rows: 0, page: 1, page_size: 50, groups: [],
        columns: [
          { key: "caller_name", label: "Old name", kind: "text", sortable: true },
          { key: "started_at", label: "Old date", kind: "datetime", sortable: true },
          { key: "calls", label: "Calls", kind: "int", sortable: false },
        ] }],
    });
    const d: CustomDefinition = {
      ...DEFAULT_DEFINITION, columns: [{ field: "caller_name", label: "  Who rang " }, { field: "started_at", label: null }],
      orientation: "portrait", paper: "letter", date_format: "yyyy-mm-dd", duration_format: "seconds",
    };
    const shown = presented(result, d, makeFields());
    expect(shown.tables[0]!.columns.map((c) => c.label)).toEqual(["Who rang", "Date and time", "Calls"]);
    expect(shown.page).toEqual({ orientation: "portrait", paper: "letter" });
    expect(shown.formats).toEqual({ date: "yyyy-mm-dd", duration: "seconds" });
  });
});
