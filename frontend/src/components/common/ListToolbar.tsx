// The find box, Filter menu, count line and Clear for a long list. Pairs with useListControls.
import { FilterIcon, SearchIcon } from "lucide-react";
import { useId, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { useIsMobile } from "@/hooks/use-mobile";
import { PhoneListBar } from "./PhoneFilters";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

interface ToolbarControls<F extends string> {
  query: string;
  setQuery: (q: string) => void;
  filters: Record<F, { label: string; options: Array<{ value: string; label: string }> }>;
  active: Record<F, string[]>;
  setFilter: (f: F, values: string[]) => void;
  clear: () => void;
  visible: readonly unknown[];
  total: number;
  filtering: boolean;
  sortAnnouncement: string;
}

export function ListToolbar<F extends string>({
  controls,
  searchLabel,
  filters,
  actions,
  noun,
}: {
  controls: ToolbarControls<F>;
  searchLabel: string;
  /** Which of the controls' filters to offer, in order; all when omitted. */
  filters?: F[];
  /** Buttons that sit after the Filter button, such as an upload menu. */
  actions?: ReactNode;
  /** What the list holds, plural ("members"): titles the phone filter sheet. */
  noun: string;
}) {
  const id = useId();
  const isMobile = useIsMobile();
  const names = filters ?? (Object.keys(controls.filters) as F[]);
  // Only values that match an option now count: a kept value whose option is gone has no checkbox to untick.
  const picked = names.reduce(
    (n, f) => n + (controls.active[f] ?? []).filter((v) => controls.filters[f].options.some((o) => o.value === v)).length,
    0,
  );

  const searchBox = (
    <div className="relative min-w-48 flex-1">
      <SearchIcon aria-hidden="true" className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
      <Input
        type="search"
        aria-label={searchLabel}
        autoComplete="off"
        spellCheck={false}
        value={controls.query}
        onChange={(e) => controls.setQuery(e.target.value)}
        // Enter is for finding, not for saving the form the list may sit in.
        onKeyDown={(e) => {
          if (e.key === "Enter") e.preventDefault();
        }}
        className="min-h-11 pl-8 sm:min-h-0"
      />
    </div>
  );
  const fieldsets = (rowClass: string) => (
    <>
        {names.map((f) => (
          <fieldset key={f} className="space-y-2">
            <legend className="mb-1 text-sm font-medium">{controls.filters[f].label}</legend>
            {controls.filters[f].options.map((o) => {
              const boxId = `${id}-${f}-${o.value}`;
              const on = controls.active[f].includes(o.value);
              return (
                <label key={o.value} htmlFor={boxId} className={rowClass}>
                  <Checkbox
                    id={boxId}
                    checked={on}
                    onCheckedChange={(v) =>
                      controls.setFilter(
                        f,
                        v === true ? [...controls.active[f], o.value] : controls.active[f].filter((x) => x !== o.value),
                      )
                    }
                  />
                  {o.label}
                </label>
              );
            })}
          </fieldset>
        ))}
    </>
  );

  const chips = names.flatMap((f) =>
    controls.filters[f].options
      .filter((o) => controls.active[f].includes(o.value))
      .map((o) => ({ key: `${f}:${o.value}`, label: controls.filters[f].label, value: o.label })),
  );
  const removeChip = (key: string) => {
    const at = key.indexOf(":");
    const f = key.slice(0, at) as F;
    const value = key.slice(at + 1);
    controls.setFilter(f, controls.active[f].filter((v) => v !== value));
  };

  return (
    <div className="space-y-2">
      {isMobile && names.length > 0 ? (
        <>
          <PhoneListBar
            search={searchBox}
            chips={chips}
            onRemove={removeChip}
            onClearAll={controls.clear}
            title={`Filter ${noun}`}
            doneLabel={`Show ${noun}`}
          >
            {fieldsets("flex min-h-11 items-center gap-2 text-sm")}
          </PhoneListBar>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </>
      ) : (
        <div className="flex flex-wrap items-start gap-2">
          {searchBox}
          {names.length > 0 && (
            <Popover>
              <PopoverTrigger asChild>
                <Button type="button" variant="outline" className="min-h-11 sm:min-h-0">
                  <FilterIcon data-icon="inline-start" aria-hidden="true" />
                  Filter{picked > 0 ? ` (${picked})` : ""}
                </Button>
              </PopoverTrigger>
              <PopoverContent className="w-72 space-y-4">
                {fieldsets("flex min-h-11 items-center gap-2 text-sm sm:min-h-8")}
              </PopoverContent>
            </Popover>
          )}
          {actions}
        </div>
      )}
      {/* Always mounted so screen readers hear the count and the sort change. */}
      <div className="flex min-h-5 items-center gap-3 text-sm text-muted-foreground">
        <span role="status">{controls.filtering ? `Showing ${controls.visible.length} of ${controls.total}` : ""}</span>
        {controls.filtering && (
          <Button type="button" variant="link" size="sm" className="min-h-11 sm:min-h-0" onClick={controls.clear}>
            Clear
          </Button>
        )}
      </div>
      <span role="status" className="sr-only">
        {controls.sortAnnouncement}
      </span>
    </div>
  );
}
