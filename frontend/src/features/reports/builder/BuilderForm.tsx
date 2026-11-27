// The custom report builder's form: columns, grouping and sort, layout, page and formats. Every choice is a native
// select or radio with a visible label or legend; choices that don't fit yet are disabled with a line saying why.
import { useId, type ReactNode } from "react";
import { Segmented } from "@/components/common/Segmented";
import { NativeSelect } from "@/components/ui/native-select";
import { SectionHead } from "@/features/dashboard/SectionHead";
import { useCan } from "@/lib/capabilities";
import type { CustomDefinition, DateFormat, DurationFormat, FieldInfo, GroupBy, Layout } from "../types";
import { ColumnPicker } from "./ColumnPicker";
import { DATE_GROUPS, setGroupBy, setSort } from "./definition";

const GROUPS: { value: GroupBy; label: string }[] = [
  { value: "none", label: "No grouping" },
  { value: "hour", label: "Date: by hour" },
  { value: "day", label: "Date: by day" },
  { value: "week", label: "Date: by week" },
  { value: "month", label: "Date: by month" },
  { value: "department", label: "Department" },
  { value: "person", label: "Person" },
  { value: "caller", label: "Caller number" },
  { value: "outcome", label: "Outcome" },
];

const DATES: { value: DateFormat; label: string }[] = [
  { value: "d mmm yyyy", label: "24 Nov 2026" },
  { value: "dd/mm/yyyy", label: "24/11/2026" },
  { value: "yyyy-mm-dd", label: "2026-11-24" },
];

const LENGTHS: { value: DurationFormat; label: string }[] = [
  { value: "m:ss", label: "m:ss" },
  { value: "h:mm:ss", label: "h:mm:ss" },
  { value: "seconds", label: "Seconds" },
];

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="space-y-4 border-t border-board-rule pt-6 first:border-t-0 first:pt-0">
      <SectionHead id={id} title={title} />
      {children}
    </section>
  );
}

function Why({ children }: { children: ReactNode }) {
  return <p className="mt-1.5 text-sm text-muted-foreground">{children}</p>;
}

export function BuilderForm({ fields, value, onChange }: {
  fields: FieldInfo[];
  value: CustomDefinition;
  onChange: (next: CustomDefinition) => void;
}) {
  const id = useId();
  const can = useCan();
  const set = (patch: Partial<CustomDefinition>) => onChange({ ...value, ...patch });

  // The server refuses caller grouping without calls.view (CallerGroupRefused). A definition that already groups by
  // caller keeps the choice, so the select shows what the report does; the preview then says why it can't run.
  const groups = GROUPS.filter((g) => g.value !== "caller" || can("calls.view") || value.group_by === "caller");
  const grouped = value.group_by !== "none";
  const byDate = DATE_GROUPS.includes(value.group_by);

  const byKey = new Map(fields.map((f) => [f.key, f]));
  const sortable = value.columns.filter((c) => byKey.get(c.field)?.sortable);
  const nameOf = (c: CustomDefinition["columns"][number]) => c.label?.trim() || byKey.get(c.field)!.label;

  const layouts: { value: Layout; label: string; disabled?: boolean }[] = [
    { value: "table", label: "Table" },
    { value: "summary", label: "Grouped summary", disabled: !grouped },
    { value: "chart_and_table", label: "Chart and table", disabled: !grouped },
  ];

  return (
    <div className="space-y-8">
      <Section id={`${id}-columns`} title="Columns">
        <ColumnPicker fields={fields} value={value} onChange={onChange} />
      </Section>

      <Section id={`${id}-group`} title="Group and sort">
        <div className="flex flex-wrap gap-x-6 gap-y-4">
          <div className="w-full space-y-1.5 sm:w-56">
            <label htmlFor={`${id}-group-by`} className="block text-xs font-medium text-muted-foreground">
              Group by
            </label>
            <NativeSelect
              id={`${id}-group-by`}
              value={value.group_by}
              onChange={(e) => onChange(setGroupBy(value, e.target.value as GroupBy))}
            >
              {groups.map((g) => (
                <option key={g.value} value={g.value}>
                  {g.label}
                </option>
              ))}
            </NativeSelect>
          </div>
          <div className="w-full space-y-1.5 sm:w-56">
            <label htmlFor={`${id}-sort`} className="block text-xs font-medium text-muted-foreground">
              Sort by
            </label>
            <NativeSelect
              id={`${id}-sort`}
              value={value.sort ?? ""}
              onChange={(e) => onChange(setSort(value, e.target.value || null))}
            >
              <option value="">Newest first</option>
              {sortable.map((c) => (
                <option key={c.field} value={c.field}>
                  {nameOf(c)}
                </option>
              ))}
            </NativeSelect>
          </div>
        </div>
        <Segmented
          name={`${id}-order`}
          legend="Order"
          value={value.desc ? "desc" : "asc"}
          onChange={(v) => set({ desc: v === "desc" })}
          choices={[
            { value: "desc", label: "Largest or latest first" },
            // Newest first has one direction.
            { value: "asc", label: "Smallest or earliest first", disabled: value.sort === null },
          ]}
        />
      </Section>

      <Section id={`${id}-layout`} title="Layout">
        <div>
          <Segmented name={`${id}-layout-choice`} legend="Layout" value={value.layout} onChange={(layout) => set({ layout })}
            choices={layouts} />
          {!grouped && <Why>Choose what to group by first.</Why>}
        </div>
        {value.layout === "chart_and_table" && (
          <div>
            <Segmented
              name={`${id}-chart`}
              legend="Chart"
              value={value.chart}
              onChange={(chart) => set({ chart })}
              choices={[
                { value: "bars", label: "Bars" },
                { value: "line", label: "Line", disabled: !byDate },
              ]}
            />
            {!byDate && <Why>A line chart needs grouping by date.</Why>}
          </div>
        )}
      </Section>

      <Section id={`${id}-page`} title="Page">
        <div className="flex flex-wrap gap-x-6 gap-y-4">
          <Segmented
            name={`${id}-orientation`}
            legend="Orientation"
            value={value.orientation}
            onChange={(orientation) => set({ orientation })}
            choices={[
              { value: "portrait", label: "Portrait" },
              { value: "landscape", label: "Landscape" },
            ]}
          />
          <Segmented
            name={`${id}-paper`}
            legend="Paper"
            value={value.paper}
            onChange={(paper) => set({ paper })}
            choices={[
              { value: "a4", label: "A4" },
              { value: "letter", label: "Letter" },
            ]}
          />
        </div>
      </Section>

      <Section id={`${id}-formats`} title="Formats">
        <div className="flex flex-wrap gap-x-6 gap-y-4">
          <Segmented name={`${id}-dates`} legend="Dates" value={value.date_format}
            onChange={(date_format) => set({ date_format })} choices={DATES} />
          <Segmented name={`${id}-lengths`} legend="Lengths" value={value.duration_format}
            onChange={(duration_format) => set({ duration_format })} choices={LENGTHS} />
        </div>
      </Section>
    </div>
  );
}
