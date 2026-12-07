// Find, filter and sort for long lists, with the view kept in sessionStorage so editing a row and coming back
// (or reloading the tab) finds the list as it was left.
import { useEffect, useMemo, useState } from "react";

export type SortDirection = "asc" | "desc";

export interface FilterOption<T> {
  value: string;
  label: string;
  test: (row: T) => boolean;
}
export interface FilterDef<T> {
  label: string;
  options: Array<FilterOption<T>>;
}

interface Saved<K extends string, F extends string> {
  query: string;
  sort: { key: K; direction: SortDirection };
  chosen: Record<F, string[]>;
}

/** Case- and accent-insensitive text for matching. NFD drops the accents (Latin and Arabic marks alike); NFC puts it back together. */
export function foldText(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").normalize("NFC").toLocaleLowerCase();
}

const capitalise = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function read(storageKey: string | undefined): unknown {
  if (!storageKey) return null;
  try {
    const raw = window.sessionStorage.getItem(storageKey);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function write(storageKey: string | undefined, value: unknown) {
  if (!storageKey) return;
  try {
    window.sessionStorage.setItem(storageKey, JSON.stringify(value));
  } catch {
    /* storage is full or blocked: the list works, it just isn't kept */
  }
}

export function useListControls<T, K extends string, F extends string = never>({
  rows,
  searchText,
  sorters,
  initialSort,
  firstDirection = "asc",
  labels,
  filters,
  storageKey,
}: {
  rows: readonly T[];
  /** Text a row is matched against (case and accents ignored). */
  searchText: (row: T) => string;
  /** A sorter returns null for a row with nothing to rank; those go last whichever way the column sorts. */
  sorters: Record<K, (row: T) => string | number | null>;
  initialSort: { key: K; direction: SortDirection };
  /** The direction a column sorts in when first chosen: "asc" for names (A first), "desc" for counts (most first). */
  firstDirection?: SortDirection;
  /** Column names for the live region; a key's capitalised text when missing. */
  labels?: Partial<Record<K, string>>;
  /** Options within one filter match either (OR); separate filters must all match (AND). */
  filters?: Record<F, FilterDef<T>>;
  /** Where the view is kept, e.g. `ng:list:members:{tenantId}`. No key, nothing kept. */
  storageKey?: string;
}) {
  const filterDefs = useMemo(() => (filters ?? {}) as Record<F, FilterDef<T>>, [filters]);

  const load = (key: string | undefined): Saved<K, F> => {
    const saved = read(key) as Partial<Saved<K, F>> | null;
    const chosen = {} as Record<F, string[]>;
    for (const f of Object.keys(filterDefs) as F[]) {
      const got = saved?.chosen?.[f];
      chosen[f] = Array.isArray(got) ? got.filter((v): v is string => typeof v === "string") : [];
    }
    const s = saved?.sort;
    const sort =
      s && Object.hasOwn(sorters, s.key) && (s.direction === "asc" || s.direction === "desc")
        ? { key: s.key, direction: s.direction }
        : initialSort;
    return { query: typeof saved?.query === "string" ? saved.query : "", sort, chosen };
  };

  const [state, setState] = useState(() => ({ key: storageKey, view: load(storageKey) }));
  // A different organisation has its own kept view: take it, never carry this one across.
  let current = state;
  if (state.key !== storageKey) {
    current = { key: storageKey, view: load(storageKey) };
    setState(current);
  }
  const { query, sort, chosen } = current.view;
  const [announced, setAnnounced] = useState("");

  useEffect(() => {
    write(storageKey, { query, sort, chosen });
  }, [storageKey, query, sort, chosen]);

  const update = (patch: Partial<Saved<K, F>>) => setState((s) => ({ key: s.key, view: { ...s.view, ...patch } }));

  const visibleIndexes = useMemo(() => {
    const q = foldText(query.trim());
    const picked = liveFilters(filterDefs, chosen);
    const indexes: number[] = [];
    rows.forEach((row, i) => {
      if (q && !foldText(searchText(row)).includes(q)) return;
      const pass = picked.every((f) => filterDefs[f].options.some((o) => chosen[f].includes(o.value) && o.test(row)));
      if (pass) indexes.push(i);
    });
    const value = sorters[sort.key];
    const dir = sort.direction === "asc" ? 1 : -1;
    const keys = indexes.map((i) => value(rows[i] as T));
    const order = indexes.map((_, n) => n);
    order.sort((a, b) => {
      const va = keys[a];
      const vb = keys[b];
      if (va === null || vb === null) return va === vb ? a - b : va === null ? 1 : -1;
      if (typeof va === "number" && typeof vb === "number") return (va - vb) * dir || a - b;
      return String(va).localeCompare(String(vb), undefined, { sensitivity: "base", numeric: true }) * dir || a - b;
    });
    return order.map((n) => indexes[n] as number);
  }, [rows, query, sort, chosen, searchText, sorters, filterDefs]);

  const visible = useMemo(() => visibleIndexes.map((i) => rows[i] as T), [visibleIndexes, rows]);

  const toggleSort = (key: K) => {
    const next: Saved<K, F>["sort"] =
      sort.key === key
        ? { key, direction: sort.direction === "asc" ? "desc" : "asc" }
        : { key, direction: firstDirection };
    update({ sort: next });
    setAnnounced(`Sorted by ${labels?.[key] ?? capitalise(key)}, ${next.direction === "asc" ? "A to Z" : "Z to A"}`);
  };

  const ariaSort = (key: K): "ascending" | "descending" | "none" =>
    sort.key === key ? (sort.direction === "asc" ? "ascending" : "descending") : "none";

  const setFilter = (f: F, values: string[]) => update({ chosen: { ...chosen, [f]: values } });

  const clear = () => {
    const none = {} as Record<F, string[]>;
    for (const f of Object.keys(filterDefs) as F[]) none[f] = [];
    update({ query: "", chosen: none });
  };

  const filtering = query.trim() !== "" || liveFilters(filterDefs, chosen).length > 0;

  return {
    query,
    setQuery: (q: string) => update({ query: q }),
    sort,
    toggleSort,
    ariaSort,
    active: chosen,
    setFilter,
    clear,
    visible,
    visibleIndexes,
    total: rows.length,
    filtering,
    sortAnnouncement: announced,
    filters: filterDefs,
  };
}

/** Filters with a chosen value that matches a current option. A kept value whose option isn't there (yet) is ignored, not dropped. */
function liveFilters<T, F extends string>(defs: Record<F, FilterDef<T>>, chosen: Record<F, string[]>): F[] {
  return (Object.keys(defs) as F[]).filter((f) => defs[f].options.some((o) => chosen[f]?.includes(o.value)));
}
