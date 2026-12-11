import { PhoneFilterSheet } from "@/components/common/PhoneFilters";
import type { CallLogFilters } from "@/types/api";
import { FilterFields } from "./FilterBar";
import type { UpdateOptions } from "./useCallLogFilters";

/** Every filter but the search box, in a sheet from the bottom, for phones. Changes apply as they're made. */
export function FilterSheet({
  open,
  onOpenChange,
  filters,
  canFilterTenant,
  onChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  filters: CallLogFilters;
  canFilterTenant: boolean;
  onChange: (partial: Partial<CallLogFilters>, options?: UpdateOptions) => void;
}) {
  return (
    <PhoneFilterSheet open={open} onOpenChange={onOpenChange} title="Filter calls" doneLabel="Show calls">
      <FilterFields filters={filters} canFilterTenant={canFilterTenant} onChange={onChange} />
    </PhoneFilterSheet>
  );
}
