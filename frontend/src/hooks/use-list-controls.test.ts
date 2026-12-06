import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useListControls } from "./use-list-controls";

interface P {
  name: string;
  dept: string;
  email: string;
  pin: boolean;
}
const ROWS: P[] = [
  { name: "Ali", dept: "Sales", email: "ali@x.com", pin: true },
  { name: "محمد علي", dept: "Support", email: "", pin: false },
  { name: "José", dept: "Sales", email: "jose@x.com", pin: false },
  { name: "Zed", dept: "Billing", email: "zed@x.com", pin: true },
  { name: "Bea", dept: "Support", email: "bea@x.com", pin: true },
];
const searchText = (p: P) => `${p.name} ${p.dept} ${p.email}`;
const sorters = { name: (p: P) => p.name, dept: (p: P) => p.dept };
const filters = {
  dept: {
    label: "Department",
    options: ["Sales", "Support", "Billing"].map((d) => ({ value: d, label: d, test: (p: P) => p.dept === d })),
  },
  pin: {
    label: "PIN",
    options: [{ value: "set", label: "Set", test: (p: P) => p.pin }],
  },
};
const setup = (storageKey?: string) =>
  renderHook(
    (key: string | undefined) =>
      useListControls<P, "name" | "dept", "dept" | "pin">({ rows: ROWS, searchText, sorters, initialSort: { key: "name", direction: "asc" }, filters, storageKey: key }),
    { initialProps: storageKey },
  );

afterEach(() => {
  sessionStorage.clear();
  vi.restoreAllMocks();
});

describe("useListControls", () => {
  it("finds ignoring case and accents, and matches Arabic", () => {
    const { result } = setup();
    act(() => result.current.setQuery("JOSE"));
    expect(result.current.visible.map((p) => p.name)).toEqual(["José"]);
    act(() => result.current.setQuery("محمد"));
    expect(result.current.visible.map((p) => p.name)).toEqual(["محمد علي"]);
    act(() => result.current.setQuery("ali"));
    expect(result.current.visible.map((p) => p.name)).toContain("Ali");
  });

  it("ORs options inside a filter and ANDs separate filters", () => {
    const { result } = setup();
    act(() => result.current.setFilter("dept", ["Sales", "Billing"]));
    expect(result.current.visible.map((p) => p.name)).toEqual(["Ali", "José", "Zed"]);
    act(() => result.current.setFilter("pin", ["set"]));
    expect(result.current.visible.map((p) => p.name)).toEqual(["Ali", "Zed"]);
  });

  it("maps visibleIndexes back to the original rows", () => {
    const { result } = setup();
    act(() => result.current.setFilter("dept", ["Support"]));
    act(() => result.current.toggleSort("name")); // already ascending: now descending
    expect(result.current.visibleIndexes.map((i) => ROWS[i]!.name)).toEqual(result.current.visible.map((p) => p.name));
    expect(result.current.visibleIndexes).toEqual([1, 4]);
  });

  it("reports filtering and clears everything", () => {
    const { result } = setup();
    expect(result.current.filtering).toBe(false);
    act(() => result.current.setQuery("a"));
    act(() => result.current.setFilter("pin", ["set"]));
    expect(result.current.filtering).toBe(true);
    act(() => result.current.clear());
    expect(result.current.filtering).toBe(false);
    expect(result.current.query).toBe("");
    expect(result.current.active.pin).toEqual([]);
    expect(result.current.visible).toHaveLength(5);
  });

  it("keeps the view under its key and not for another organisation", () => {
    const first = setup("ng:list:members:1");
    act(() => first.result.current.setQuery("zed"));
    act(() => first.result.current.setFilter("pin", ["set"]));
    act(() => first.result.current.toggleSort("name"));
    first.unmount();

    const again = setup("ng:list:members:1");
    expect(again.result.current.query).toBe("zed");
    expect(again.result.current.active.pin).toEqual(["set"]);
    expect(again.result.current.sort.direction).toBe("desc");

    again.rerender("ng:list:members:2");
    expect(again.result.current.query).toBe("");
    expect(again.result.current.active.pin).toEqual([]);
    expect(again.result.current.sort.direction).toBe("asc");
    expect(JSON.parse(sessionStorage.getItem("ng:list:members:1")!).query).toBe("zed");
  });

  it("still works when sessionStorage throws", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("full");
    });
    const { result } = setup("ng:list:members:1");
    act(() => result.current.setQuery("bea"));
    expect(result.current.visible.map((p) => p.name)).toEqual(["Bea"]);
  });

  it("announces the sort after two clicks", () => {
    const { result } = setup();
    expect(result.current.sortAnnouncement).toBe("");
    act(() => result.current.toggleSort("dept"));
    expect(result.current.sortAnnouncement).toBe("Sorted by Dept, A to Z");
    act(() => result.current.toggleSort("dept"));
    expect(result.current.sortAnnouncement).toBe("Sorted by Dept, Z to A");
  });
});

describe("a kept filter whose options load later", () => {
  it("stays applied and stored once its option appears", () => {
    sessionStorage.setItem(
      "ng:list:staff:1",
      JSON.stringify({ query: "", sort: { key: "name", direction: "asc" }, chosen: { dept: ["Sales"], pin: [] } }),
    );
    const useStaff = (rows: P[]) => {
      const opts = [...new Set(rows.map((r) => r.dept))].map((d) => ({ value: d, label: d, test: (p: P) => p.dept === d }));
      return useListControls<P, "name", "dept">({
        rows,
        searchText,
        sorters: { name: (p) => p.name },
        initialSort: { key: "name", direction: "asc" },
        filters: { dept: { label: "Department", options: opts } },
        storageKey: "ng:list:staff:1",
      });
    };
    const { result, rerender } = renderHook(({ rows }) => useStaff(rows), { initialProps: { rows: [] as P[] } });
    expect(result.current.filtering).toBe(false);
    expect(JSON.parse(sessionStorage.getItem("ng:list:staff:1")!).chosen.dept).toEqual(["Sales"]);
    rerender({ rows: ROWS });
    expect(result.current.active.dept).toEqual(["Sales"]);
    expect(result.current.visible.map((p) => p.name)).toEqual(["Ali", "José"]);
    expect(JSON.parse(sessionStorage.getItem("ng:list:staff:1")!).chosen.dept).toEqual(["Sales"]);
  });

  it("does not hide everything when no chosen value matches an option", () => {
    sessionStorage.setItem("ng:list:staff:2", JSON.stringify({ chosen: { dept: ["Gone"], pin: [] } }));
    const { result } = setup("ng:list:staff:2");
    expect(result.current.visible).toHaveLength(5);
    expect(result.current.filtering).toBe(false);
  });
});
