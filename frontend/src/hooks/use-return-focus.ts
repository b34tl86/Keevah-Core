import { useRef } from "react";

/**
 * For a dialog opened from state rather than a DialogTrigger, which Radix gives focus back to only when it has a
 * trigger: remember what had focus as it opens, and put focus back there when it closes (if it's still on the page).
 * Spread the result onto DialogContent.
 */
export function useReturnFocus() {
  const from = useRef<HTMLElement | null>(null);
  return {
    onOpenAutoFocus: () => {
      from.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    },
    onCloseAutoFocus: (event: Event) => {
      const target = from.current;
      from.current = null;
      if (!target?.isConnected) return;
      event.preventDefault();
      target.focus();
    },
  };
}
