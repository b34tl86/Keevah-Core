// Edits to a custom report's definition, as pure functions that keep it one the server accepts
// (backend/schemas/report_builder.py). The server's 422 stays the authority: the form prevents the rest by what it
// offers (only unchosen fields, only sortable chosen columns, layouts and charts disabled until they fit).
import { DEFAULT_DEFINITION, MAX_COLUMNS, type CustomDefinition, type FieldInfo, type GroupBy, type ReportResult } from "../types";

/** report_builder.LABEL_CONTROL. */
export const LABEL_CONTROL = "Take the control characters out of the column name.";

export const DATE_GROUPS: readonly GroupBy[] = ["hour", "day", "week", "month"];

// report_builder.has_control_characters: Unicode categories Cc, Cf, Zl and Zp. Cf takes in zero-width joiners and
// bidi marks, so an emoji sequence or an LRM is refused too, as on the server.
const CONTROL = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u;

export function hasControlCharacters(value: string): boolean {
  return CONTROL.test(value);
}

export function moveColumn(d: CustomDefinition, index: number, by: -1 | 1): CustomDefinition {
  const to = index + by;
  if (index < 0 || index >= d.columns.length || to < 0 || to >= d.columns.length) return d;
  const columns = d.columns.map((c, i) => (i === index ? d.columns[to]! : i === to ? d.columns[index]! : c));
  return { ...d, columns };
}

/** Never removes the only column, and drops a sort by the removed one (back to newest first). */
export function removeColumn(d: CustomDefinition, index: number): CustomDefinition {
  if (d.columns.length <= 1 || index < 0 || index >= d.columns.length) return d;
  const gone = d.columns[index]!.field;
  const next = { ...d, columns: d.columns.filter((_, i) => i !== index) };
  return d.sort === gone ? { ...next, sort: null, desc: true } : next;
}

/** Each field once, and at most MAX_COLUMNS. */
export function addColumn(d: CustomDefinition, field: FieldInfo): CustomDefinition {
  if (d.columns.length >= MAX_COLUMNS || d.columns.some((c) => c.field === field.key)) return d;
  return { ...d, columns: [...d.columns, { field: field.key, label: null }] };
}

/** An empty name is none (the field's own label). The rest is kept as typed: the server trims it. */
export function setLabel(d: CustomDefinition, index: number, label: string): CustomDefinition {
  return { ...d, columns: d.columns.map((c, i) => (i === index ? { ...c, label: label === "" ? null : label } : c)) };
}

/** No group allows only a table; a line chart needs a date group. */
export function setGroupBy(d: CustomDefinition, group_by: GroupBy): CustomDefinition {
  const layout = group_by === "none" ? "table" : d.layout;
  const chart = DATE_GROUPS.includes(group_by) ? d.chart : "bars";
  return { ...d, group_by, layout, chart };
}

/** null is newest first, where the order doesn't apply. */
export function setSort(d: CustomDefinition, sort: string | null): CustomDefinition {
  return sort === null ? { ...d, sort: null, desc: true } : { ...d, sort };
}

/** What the server would refuse that the form can't rule out by what it offers: a name's control characters. */
export function definitionProblems(d: CustomDefinition): string[] {
  return d.columns.some((c) => c.label !== null && hasControlCharacters(c.label)) ? [LABEL_CONTROL] : [];
}

/**
 * What the preview asks the server for: only what changes the figures. Column names, the page and the length format
 * come back from the server unchanged, so they are left at the defaults here and laid over the answer on screen
 * (`presented`), and editing them never spends a run (30 a minute per person). The date format stays where the
 * server writes it into the group names (a date grouping).
 */
export function computedPart(d: CustomDefinition): CustomDefinition {
  return {
    ...d,
    columns: d.columns.map((c) => ({ field: c.field, label: null })),
    orientation: DEFAULT_DEFINITION.orientation,
    paper: DEFAULT_DEFINITION.paper,
    duration_format: DEFAULT_DEFINITION.duration_format,
    date_format: DATE_GROUPS.includes(d.group_by) ? d.date_format : DEFAULT_DEFINITION.date_format,
  };
}

/** The server's answer to `computedPart(d)` as `d` itself would read: its column names, page and formats. */
export function presented(result: ReportResult, d: CustomDefinition, fields: FieldInfo[]): ReportResult {
  const named = new Map(d.columns.map((c) => [c.field, c.label?.trim() || fields.find((f) => f.key === c.field)?.label]));
  return {
    ...result,
    page: { orientation: d.orientation, paper: d.paper },
    formats: { date: d.date_format, duration: d.duration_format },
    tables: result.tables.map((table) => ({
      ...table,
      columns: table.columns.map((column) => ({ ...column, label: named.get(column.key) ?? column.label })),
    })),
  };
}
