import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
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
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="bottom" showCloseButton={false} className="max-h-[85dvh]">
        <SheetHeader>
          <SheetTitle>Filter calls</SheetTitle>
          <SheetDescription>The list updates as you choose.</SheetDescription>
        </SheetHeader>
        <div className="overflow-y-auto px-4">
          <FilterFields filters={filters} canFilterTenant={canFilterTenant} onChange={onChange} />
        </div>
        <SheetFooter className="pb-[max(1rem,env(safe-area-inset-bottom))]">
          <Button type="button" className="min-h-11" onClick={() => onOpenChange(false)}>
            Show calls
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
