import { useId } from "react";
import { cn } from "cn";
import { Pagination } from "@/components/common/Pagination";
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { SectionHead } from "@/features/dashboard/SectionHead";
import { SortableHead } from "@/features/users/table-parts";
import { formatCell, isNumeric } from "./cells";
import type { Column, Formats, GroupBlock, Table as ReportTableData } from "./types";

/** Text longer than this may break anywhere in print. */
const PRINT_BREAK_FROM = 30;

/**
 * One of the report's tables: the first column names each row, numbers right-align, and the total sits in the
 * foot. A head sorts (on the server) only when the server marks it sortable and the page passes onSort (R10).
 * A grouped custom table has one row group per group on the page: its name (continued from the page before, where
 * it began there), its rows, and its subtotal where it ends.
 */
export function ReportTable({ table, zone, formats = null, sort = null, desc = true, onSort, onPageChange, busy = false, canDownload = false }: {
  table: ReportTableData;
  /** The report's time zone, for date-and-time cells. */
  zone: string;
  /** A custom report's date and length formats. */
  formats?: Formats | null;
  sort?: string | null;
  desc?: boolean;
  onSort?: (key: string) => void;
  onPageChange?: (page: number) => void;
  busy?: boolean;
  /** The viewer can download the report: the print note then points to Excel or CSV for every row. */
  canDownload?: boolean;
}) {
  const id = useId();
  const [first, ...rest] = table.columns;
  if (!first) return null;
  const firstRow = (table.page - 1) * table.page_size + 1;
  const count = (n: number) => n.toLocaleString("en-GB");
  const loose = ungrouped(table.rows.length, table.groups);
  const align = (column: Column) => (isNumeric(column.kind) ? "text-right" : undefined);
  /** A subtotal or total row (`summary`) holds figures and words, not calls: its words ("Subtotal: 3 calls") print as
   *  given whatever the column's kind, and a Yes/No column holds a count, as the downloads write it. */
  const cell = (column: Column, row: Record<string, unknown>, summary: boolean) => {
    const value = row[column.key];
    if (summary && typeof value === "string") return value;
    if (summary && column.kind === "bool" && typeof value === "number") return formatCell({ ...column, kind: "int" }, value, zone);
    return formatCell(column, value, zone, formats);
  };
  // In print, long text (a summary, a pasted link) may break anywhere rather than push columns off the page. Short
  // text, numbers and dates keep their words whole: the browser would otherwise squeeze them to fit.
  const wrap = (column: Column, text: string) =>
    column.kind === "text" && text.length > PRINT_BREAK_FROM && "print:[overflow-wrap:anywhere]";
  const rowCells = (row: Record<string, unknown>, summary = false) => {
    const head = cell(first, row, summary);
    return (
      <>
        <th scope="row" className={cn("px-3 py-3 text-left font-medium whitespace-nowrap", wrap(first, head))}>{head}</th>
        {rest.map((column) => {
          const text = cell(column, row, summary);
          return <TableCell key={column.key} className={cn("tabular-nums", align(column), wrap(column, text))}>{text}</TableCell>;
        })}
      </>
    );
  };

  return (
    <section aria-labelledby={`${id}-title`} className="min-w-0 space-y-3">
      <SectionHead id={`${id}-title`} title={table.title} />
      {/* In print the table grows to the page (its heads and cells wrap, index.css) rather than scroll off it. */}
      <div className="overflow-x-auto rounded-md border bg-card [contain:inline-size] print:overflow-visible print:[contain:none]">
        <Table aria-label={table.title}>
          <TableHeader>
            <TableRow>
              {table.columns.map((column) =>
                column.sortable && onSort ? (
                  <SortableHead
                    key={column.key}
                    sort={sort === column.key ? (desc ? "descending" : "ascending") : "none"}
                    onSort={() => onSort(column.key)}
                    className={align(column)}
                  >
                    {column.label}
                  </SortableHead>
                ) : (
                  <TableHead key={column.key} scope="col" className={align(column)}>{column.label}</TableHead>
                ),
              )}
            </TableRow>
          </TableHeader>
          {table.groups.length ? (
            table.groups.map((group) => (
              <TableBody key={group.start} aria-label={group.label}>
                <TableRow className="bg-muted/50 hover:bg-muted/50">
                  <th scope="rowgroup" colSpan={table.columns.length} className="px-3 py-2 text-left font-semibold">
                    {group.continued ? `${group.label} (continued)` : group.label}
                  </th>
                </TableRow>
                {table.rows.slice(group.start, group.start + group.count).map((row, i) => (
                  <TableRow key={i}>{rowCells(row)}</TableRow>
                ))}
                {group.subtotal && (
                  <TableRow className="border-t font-semibold hover:bg-transparent">{rowCells(group.subtotal, true)}</TableRow>
                )}
              </TableBody>
            ))
          ) : (
            <TableBody>
              {table.rows.map((row, i) => (
                // Rows have no key of their own; the server's order is the order.
                <TableRow key={i}>{rowCells(row)}</TableRow>
              ))}
            </TableBody>
          )}
          {loose.length > 0 && (
            <TableBody>
              {loose.map((i) => <TableRow key={i}>{rowCells(table.rows[i]!)}</TableRow>)}
            </TableBody>
          )}
          {table.total && (
            <TableFooter>
              <TableRow className="hover:bg-transparent">{rowCells(table.total, true)}</TableRow>
            </TableFooter>
          )}
        </Table>
      </div>
      {onPageChange && table.total_rows > table.page_size && (
        <div className="print:hidden">
          <Pagination page={table.page} pageSize={table.page_size} total={table.total_rows} onPageChange={onPageChange} busy={busy} />
        </div>
      )}
      {table.rows.length > 0 && table.rows.length < table.total_rows && (
        // Print shows only the rows on screen (the PDF stops at 5,000 rows, R24, so it isn't offered here).
        <p className="hidden text-sm text-muted-foreground print:block">
          {`This print shows rows ${count(firstRow)}–${count(firstRow + table.rows.length - 1)} of ${count(table.total_rows)}.`}
          {canDownload && " Download Excel or CSV for every row."}
        </p>
      )}
    </section>
  );
}

/** Rows of a grouped page that no block covers (none, as the server builds blocks); [] for a table without groups. */
function ungrouped(rows: number, groups: GroupBlock[]): number[] {
  if (!groups.length) return [];
  return Array.from({ length: rows }, (_, i) => i).filter((i) => !groups.some((g) => i >= g.start && i < g.start + g.count));
}
