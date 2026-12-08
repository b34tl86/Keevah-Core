import { SortHeader } from "./SortHeader";

/** "Sort by" and one sort button per column, for a phone list that has no table header. */
export function SortBar<K extends string>({
  controls,
  columns,
}: {
  controls: { ariaSort(k: K): "ascending" | "descending" | "none"; toggleSort(k: K): void };
  columns: ReadonlyArray<readonly [K, string]>;
}) {
  return (
    <div role="row" className="flex flex-wrap items-center gap-x-2 pt-1">
      <span className="text-xs text-muted-foreground">Sort by</span>
      {columns.map(([key, label]) => (
        <SortHeader key={key} inForm label={label} sortKey={key} controls={controls} />
      ))}
    </div>
  );
}
