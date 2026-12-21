import { XIcon } from "lucide-react";
import { useEffect, useEffectEvent, useRef } from "react";
import { Button } from "@/components/ui/button";
import { useIsMobile } from "@/hooks/use-mobile";

/** An empty `value` shows the label alone: a chip that reads as one phrase, such as "Call #12". */
export type Chip = { key: string; label: string; value: string };

/** One removable chip per active filter, plus "Clear all". Renders nothing when there are none. */
export function RemovableChips({
  chips,
  onRemove,
  onClearAll,
  onEmptied,
}: {
  chips: Chip[];
  onRemove: (key: string) => void;
  onClearAll: () => void;
  /** Called after the last chip goes, so the caller can put focus somewhere sensible. */
  onEmptied?: () => void;
}) {
  // The button that had focus disappears with its chip: move focus to its neighbour instead.
  const phone = useIsMobile();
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
            className={
              phone
                ? "inline-flex min-h-11 max-w-full min-w-0 items-center gap-1 rounded-full border bg-card pr-0.5 pl-3 text-xs"
                : "inline-flex h-7 max-w-full min-w-0 items-center gap-1 rounded-full border bg-card pr-0.5 pl-3 text-xs"
            }
          >
            <span className="max-w-64 truncate" title={chip.value ? `${chip.label}: ${chip.value}` : chip.label}>
              {chip.value ? (
                <>
                  <span className="text-muted-foreground">{chip.label}:</span>{" "}
                  <span className="font-medium">{chip.value}</span>
                </>
              ) : (
                <span className="font-medium">{chip.label}</span>
              )}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              className={phone ? "size-11 rounded-full" : "rounded-full"}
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
        className={phone ? "min-h-11" : undefined}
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
