// Client-side search + sort for the small admin tables (users, organisations): the list controls with no filters
// and nothing kept.
import { useListControls, type SortDirection } from "./use-list-controls";

export type { SortDirection };

export function useTableControls<T, K extends string>(options: {
  rows: readonly T[];
  /** Text a row is matched against (case and accents ignored). */
  searchText: (row: T) => string;
  /** A sorter returns null for a row with nothing to rank; those go last whichever way the column sorts. */
  sorters: Record<K, (row: T) => string | number | null>;
  initialSort: { key: K; direction: SortDirection };
  /** The direction a column sorts in when first chosen: "asc" for names (A first), "desc" for counts (most first). */
  firstDirection?: SortDirection;
}) {
  const { query, setQuery, sort, toggleSort, ariaSort, visible } = useListControls<T, K>(options);
  return { query, setQuery, sort, toggleSort, ariaSort, visible };
}
