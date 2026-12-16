import { RemovableChips } from "@/components/common/RemovableChips";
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
    case "meetings":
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

  return <RemovableChips chips={chips} onRemove={(key) => onRemove(key as FilterKey)} onClearAll={onClearAll} onEmptied={onEmptied} />;
}
