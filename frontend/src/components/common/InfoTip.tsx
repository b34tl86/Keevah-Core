import { CircleHelpIcon } from "lucide-react";
import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { cn } from "cn";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

const OPEN_AFTER = 300;
const CLOSE_AFTER = 150;
/** Hover only means something with a mouse; a finger or the keyboard opens it with a tap or Enter. */
const canHover = () => window.matchMedia?.("(hover: hover) and (pointer: fine)").matches ?? false;

/**
 * A "?" beside a label that opens its explanation: hovering with a mouse, or clicking, tapping, Enter or Space.
 * Esc closes it and focus goes back to the "?". With `id`, a hidden copy of the text keeps that id, so an input
 * whose `aria-describedby` points at it is still described while the explanation is closed.
 */
export function InfoTip({ label, id, children, className }: {
  label: string;
  id?: string;
  children: ReactNode;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  // How it was opened. A hover open only shows the text: focus stays where it was (someone may be typing in the
  // field beside it), and a click then pins it open rather than closing it. A click or key open is pinned.
  const how = useRef<"hover" | "pinned" | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const later = (event: PointerEvent, next: boolean, wait: number) => {
    // A finger or pen also sends pointer events, even on a laptop that has a mouse: those open with a tap only.
    if (!canHover() || event.pointerType === "touch" || event.pointerType === "pen" || how.current === "pinned") return;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      // On close it stays "hover" until Radix asks where focus goes, so focus stays put then too.
      if (next) how.current = "hover";
      setOpen(next);
    }, wait);
  };
  const hover = {
    onPointerEnter: (event: PointerEvent) => later(event, true, OPEN_AFTER),
    onPointerLeave: (event: PointerEvent) => later(event, false, CLOSE_AFTER),
  };
  const keepFocusOnHover = (event: Event) => {
    if (how.current === "hover") event.preventDefault();
  };
  const afterClose = (event: Event) => {
    keepFocusOnHover(event);
    how.current = null;
  };

  return (
    <>
      <Popover
        open={open}
        onOpenChange={(next) => {
          clearTimeout(timer.current);
          // Esc or a click outside closes it however it opened; afterClose then decides where focus goes.
          if (next) how.current = "pinned";
          setOpen(next);
        }}
      >
        <PopoverTrigger asChild {...hover}>
          <button
            type="button"
            aria-label={`More about ${label}`}
            onClick={(event) => {
              // Already showing from a hover: the click pins it open (Radix would otherwise toggle it shut).
              if (open && how.current === "hover") {
                event.preventDefault();
                how.current = "pinned";
              }
            }}
            className={cn(
              "relative -my-1 inline-flex size-6 shrink-0 items-center justify-center rounded-full align-middle text-muted-foreground outline-none",
              "hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50",
              // A finger needs about 44px; the area grows without moving anything around it.
              "pointer-coarse:after:absolute pointer-coarse:after:-inset-2.5",
              className,
            )}
          >
            <CircleHelpIcon className="size-3.5" aria-hidden="true" />
          </button>
        </PopoverTrigger>
        <PopoverContent
          side="top"
          align="start"
          collisionPadding={16}
          onOpenAutoFocus={keepFocusOnHover}
          onCloseAutoFocus={afterClose}
          className="max-w-[min(20rem,calc(100vw-2rem))] p-3 text-sm"
          {...hover}
        >
          {children}
        </PopoverContent>
      </Popover>
      {id && (
        <span id={id} className="sr-only">
          {children}
        </span>
      )}
    </>
  );
}
