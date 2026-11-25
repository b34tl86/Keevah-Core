import { useId } from "react";
import { cn } from "cn";
import { Pagination } from "@/components/common/Pagination";
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { SectionHead } from "@/features/dashboard/SectionHead";
import { SortableHead } from "@/features/users/table-parts";
import { formatCell, isNumeric } from "./cells";
import type { Column, Table as ReportTableData } from "./types";

/**
 * One of the report's tables: the first column names each row, numbers right-align, and the total sits in the
 * foot. A head sorts (on the server) only when the server marks it sortable and the page passes onSort (R10).
 */
export function ReportTable({ table, zone, sort = null, desc = true, onSort, onPageChange, busy = false, canDownload = false }: {
  table: ReportTableData;
  /** The report's time zone, for date-and-time cells. */
  zone: string;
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
  const align = (column: Column) => (isNumeric(column.kind) ? "text-right" : undefined);
  const cell = (column: Column, row: Record<string, unknown>) => formatCell(column, row[column.key], zone);
  const rowCells = (row: Record<string, unknown>) => (
    <>
      <th scope="row" className="px-3 py-3 text-left font-medium whitespace-nowrap">{cell(first, row)}</th>
      {rest.map((column) => (
        <TableCell key={column.key} className={cn("tabular-nums", align(column))}>{cell(column, row)}</TableCell>
      ))}
    </>
  );

  return (
    <section aria-labelledby={`${id}-title`} className="min-w-0 space-y-3">
      <SectionHead id={`${id}-title`} title={table.title} />
      <div className="overflow-x-auto rounded-md border bg-card [contain:inline-size]">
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
          <TableBody>
            {table.rows.map((row, i) => (
              // Rows have no key of their own; the server's order is the order.
              <TableRow key={i}>{rowCells(row)}</TableRow>
            ))}
          </TableBody>
          {table.total && (
            <TableFooter>
              <TableRow className="hover:bg-transparent">{rowCells(table.total)}</TableRow>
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
