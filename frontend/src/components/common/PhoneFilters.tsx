import { FilterIcon } from "lucide-react";
import { useRef, useState, type ReactNode, type Ref } from "react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { RemovableChips, type Chip } from "./RemovableChips";

/** The filters of a phone list, in a sheet from the bottom. Changes apply as they're made. */
export function PhoneFilterSheet({
  open,
  onOpenChange,
  title,
  doneLabel,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  doneLabel: string;
  children: ReactNode;
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="bottom" showCloseButton={false} className="max-h-[85dvh]">
        <SheetHeader>
          <SheetTitle>{title}</SheetTitle>
          <SheetDescription>The list updates as you choose.</SheetDescription>
        </SheetHeader>
        <div className="overflow-y-auto px-4">{children}</div>
        <SheetFooter className="pb-[max(1rem,env(safe-area-inset-bottom))]">
          <Button type="button" className="min-h-11" onClick={() => onOpenChange(false)}>
            {doneLabel}
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}

/** Opens the filter sheet: "Filter", or "Filter (N)" with N filters in use. */
export function FilterButton({ count, onClick, ref }: { count: number; onClick: () => void; ref?: Ref<HTMLButtonElement> }) {
  return (
    <Button ref={ref} type="button" variant="outline" className="min-h-11 shrink-0" onClick={onClick}>
      <FilterIcon data-icon="inline-start" aria-hidden="true" />
      {count > 0 ? `Filter (${count})` : "Filter"}
    </Button>
  );
}

/** The top of a phone list: the search box and Filter button, the active filters as chips, and the sheet of fields. */
export function PhoneListBar({
  search,
  chips,
  onRemove,
  onClearAll,
  title,
  doneLabel,
  open,
  onOpenChange,
  children,
}: {
  search: ReactNode;
  chips: Chip[];
  onRemove: (key: string) => void;
  onClearAll: () => void;
  title: string;
  doneLabel: string;
  children: ReactNode;
} & (
  | { /** The sheet's state, when the page controls it: given together with onOpenChange. */ open: boolean; onOpenChange: (open: boolean) => void }
  | { open?: undefined; onOpenChange?: undefined }
)) {
  const button = useRef<HTMLButtonElement>(null);
  const [own, setOwn] = useState(false);
  // One without the other would be a sheet that can't close or can't open: keep the bar's own state then.
  const controlled = open !== undefined && onOpenChange !== undefined;
  const isOpen = controlled ? open : own;
  const setOpen = controlled ? onOpenChange : setOwn;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-2">
        {search}
        <FilterButton ref={button} count={chips.length} onClick={() => setOpen(true)} />
      </div>
      <RemovableChips chips={chips} onRemove={onRemove} onClearAll={onClearAll} onEmptied={() => button.current?.focus()} />
      <PhoneFilterSheet open={isOpen} onOpenChange={setOpen} title={title} doneLabel={doneLabel}>
        {children}
      </PhoneFilterSheet>
    </div>
  );
}
