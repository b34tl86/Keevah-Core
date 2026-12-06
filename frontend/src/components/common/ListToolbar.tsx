// The find box, Filter menu, count line and Clear for a long list. Pairs with useListControls.
import { FilterIcon, SearchIcon } from "lucide-react";
import { useId } from "react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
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
}: {
  controls: ToolbarControls<F>;
  searchLabel: string;
  /** Which of the controls' filters to offer, in order; all when omitted. */
  filters?: F[];
}) {
  const id = useId();
  const names = filters ?? (Object.keys(controls.filters) as F[]);
  const picked = names.reduce((n, f) => n + (controls.active[f]?.length ?? 0), 0);

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-48 flex-1">
          <SearchIcon aria-hidden="true" className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            type="search"
            aria-label={searchLabel}
            autoComplete="off"
            spellCheck={false}
            value={controls.query}
            onChange={(e) => controls.setQuery(e.target.value)}
            className="pl-8"
          />
        </div>
        {names.length > 0 && (
          <Popover>
            <PopoverTrigger asChild>
              <Button type="button" variant="outline">
                <FilterIcon data-icon="inline-start" aria-hidden="true" />
                Filter{picked > 0 ? ` (${picked})` : ""}
              </Button>
            </PopoverTrigger>
            <PopoverContent className="w-72 space-y-4">
              {names.map((f) => (
                <fieldset key={f} className="space-y-2">
                  <legend className="mb-1 text-sm font-medium">{controls.filters[f].label}</legend>
                  {controls.filters[f].options.map((o) => {
                    const boxId = `${id}-${f}-${o.value}`;
                    const on = controls.active[f].includes(o.value);
                    return (
                      <div key={o.value} className="flex items-center gap-2">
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
                        <label htmlFor={boxId} className="text-sm">
                          {o.label}
                        </label>
                      </div>
                    );
                  })}
                </fieldset>
              ))}
            </PopoverContent>
          </Popover>
        )}
      </div>
      {/* Always mounted so screen readers hear the count and the sort change. */}
      <div className="flex min-h-5 items-center gap-3 text-sm text-muted-foreground">
        <span role="status">{controls.filtering ? `Showing ${controls.visible.length} of ${controls.total}` : ""}</span>
        {controls.filtering && (
          <Button type="button" variant="link" size="sm" onClick={controls.clear}>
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
