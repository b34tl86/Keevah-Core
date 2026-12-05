import { XIcon } from "lucide-react";
import { useEffect, useEffectEvent, useRef } from "react";
import { Button } from "@/components/ui/button";
import { formatCalendarDay } from "@/lib/format";
import { DISPOSITIONS } from "@/lib/status";
import type { CallLogFilters } from "@/types/api";
import { languageName } from "./language";
import { FILTER_KEYS, FILTER_LABELS, type FilterKey } from "./useCallLogFilters";

function chipValue(key: FilterKey, filters: CallLogFilters, tenantNames: Map<number, string>): string {
  switch (key) {
    case "q":
      return `“${filters.q}”`;
    case "disposition":
      return filters.disposition ? DISPOSITIONS[filters.disposition].label : "";
    case "flagged":
    case "spam":
    case "needs_attention":
    case "return_calls":
      return "Yes";
    case "date_from":
    case "date_to":
      return filters[key] ? formatCalendarDay(filters[key]) : "";
    case "language":
      return filters.language ? languageName(filters.language) : "";
    case "tenant_id":
      return filters.tenant_id === undefined ? "" : (tenantNames.get(filters.tenant_id) ?? `#${filters.tenant_id}`);
    default:
      return String(filters[key] ?? "");
  }
}

/** One removable chip per active filter, plus "Clear all". Renders nothing when no filter is set. */
export function FilterChips({
  filters,
  tenantNames,
  onRemove,
  onClearAll,
  onEmptied,
}: {
  filters: CallLogFilters;
  tenantNames: Map<number, string>;
  onRemove: (key: FilterKey) => void;
  onClearAll: () => void;
  /** Called after the last chip goes, so the caller can put focus somewhere sensible. */
  onEmptied?: () => void;
}) {
  const chips = FILTER_KEYS.filter((key) => filters[key] !== undefined).map((key) => ({
    key,
    label: FILTER_LABELS[key],
    value: chipValue(key, filters, tenantNames),
  }));

  // The button that had focus disappears with its chip: move focus to its neighbour instead.
  const listRef = useRef<HTMLUListElement>(null);
  const focusIndex = useRef<number | null>(null);
  const emptied = useEffectEvent(() => onEmptied?.());
  const signature = chips.map((chip) => chip.key).join(",");
  useEffect(() => {
    const index = focusIndex.current;
    if (index === null) return;
    focusIndex.current = null;
    const buttons = listRef.current?.querySelectorAll<HTMLButtonElement>("[data-remove-filter]");
    const next = buttons?.[Math.min(index, buttons.length - 1)];
    if (next) next.focus();
    else emptied();
  }, [signature]);

  if (!chips.length) return null;

  return (
    <div className="flex flex-wrap items-center gap-2">
      <ul ref={listRef} aria-label="Active filters" className="flex min-w-0 flex-wrap items-center gap-2">
        {chips.map((chip, index) => (
          <li
            key={chip.key}
            className="inline-flex h-7 max-w-full min-w-0 items-center gap-1 rounded-full border bg-card pr-0.5 pl-3 text-xs"
          >
            <span className="max-w-64 truncate" title={`${chip.label}: ${chip.value}`}>
              <span className="text-muted-foreground">{chip.label}:</span>{" "}
              <span className="font-medium">{chip.value}</span>
            </span>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              className="rounded-full"
              aria-label={`Remove filter: ${chip.label}`}
              data-remove-filter=""
              onClick={() => {
                focusIndex.current = index;
                onRemove(chip.key);
              }}
            >
              <XIcon aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ul>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={() => {
          focusIndex.current = 0;
          onClearAll();
        }}
      >
        Clear all
      </Button>
    </div>
  );
}
