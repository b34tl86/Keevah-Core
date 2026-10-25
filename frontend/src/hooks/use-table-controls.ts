// Client-side search + sort for the small admin tables (users, organisations).
import { useMemo, useState } from "react";

export type SortDirection = "asc" | "desc";

export function useTableControls<T, K extends string>({
  rows,
  searchText,
  sorters,
  initialSort,
  firstDirection = "asc",
}: {
  rows: readonly T[];
  /** Text a row is matched against (lower-cased internally). */
  searchText: (row: T) => string;
  /** A sorter returns null for a row with nothing to rank; those go last whichever way the column sorts. */
  sorters: Record<K, (row: T) => string | number | null>;
  initialSort: { key: K; direction: SortDirection };
  /** The direction a column sorts in when first chosen: "asc" for names (A first), "desc" for counts (most first). */
  firstDirection?: SortDirection;
}) {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState(initialSort);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = q ? rows.filter((row) => searchText(row).toLowerCase().includes(q)) : [...rows];
    const value = sorters[sort.key];
    const dir = sort.direction === "asc" ? 1 : -1;
    return filtered.sort((a, b) => {
      const va = value(a);
      const vb = value(b);
      if (va === null || vb === null) return va === vb ? 0 : va === null ? 1 : -1;
      if (typeof va === "number" && typeof vb === "number") return (va - vb) * dir;
      return String(va).localeCompare(String(vb), undefined, { sensitivity: "base", numeric: true }) * dir;
    });
  }, [rows, query, sort, searchText, sorters]);

  const toggleSort = (key: K) =>
    setSort((s) =>
      s.key === key ? { key, direction: s.direction === "asc" ? "desc" : "asc" } : { key, direction: firstDirection },
    );

  const ariaSort = (key: K): "ascending" | "descending" | "none" =>
    sort.key === key ? (sort.direction === "asc" ? "ascending" : "descending") : "none";

  return { query, setQuery, sort, toggleSort, ariaSort, visible };
}
