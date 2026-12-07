// A column heading that sorts: a real <button> inside a <th aria-sort> (tables) or inside the column label
// (lists in a form, which have no table). The arrow shows the column in use.
import { ArrowDownIcon, ArrowUpIcon, ChevronsUpDownIcon } from "lucide-react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { TableHead } from "@/components/ui/table";

interface SortControls<K extends string> {
  ariaSort: (key: K) => "ascending" | "descending" | "none";
  toggleSort: (key: K) => void;
}

export function SortHeader<K extends string>({
  label,
  sortKey,
  controls,
  inForm = false,
  className,
}: {
  label: string;
  sortKey: K;
  controls: SortControls<K>;
  /** True outside a table: the label is a column header role instead of a th. */
  inForm?: boolean;
  className?: string;
}) {
  const sort = controls.ariaSort(sortKey);
  const Icon = sort === "ascending" ? ArrowUpIcon : sort === "descending" ? ArrowDownIcon : ChevronsUpDownIcon;
  const button = (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      className={cn(
        "-ml-2.5 min-h-11 text-xs sm:min-h-0 font-semibold tracking-[0.06em] uppercase",
        inForm ? "text-muted-foreground" : "text-board-head-foreground hover:bg-white/10 hover:text-white",
      )}
      onClick={() => controls.toggleSort(sortKey)}
    >
      {label}
      <Icon data-icon="inline-end" aria-hidden="true" className={cn(sort === "none" ? "opacity-60" : "opacity-100")} />
    </Button>
  );
  return inForm ? (
    <span role="columnheader" aria-sort={sort} className={className}>
      {button}
    </span>
  ) : (
    <TableHead scope="col" aria-sort={sort} className={className}>
      {button}
    </TableHead>
  );
}
