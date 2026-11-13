import { CircleHelpIcon } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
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
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  const later = (next: boolean, wait: number) => {
    if (!canHover()) return;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setOpen(next), wait);
  };
  const hover = {
    onPointerEnter: () => later(true, OPEN_AFTER),
    onPointerLeave: () => later(false, CLOSE_AFTER),
  };

  return (
    <>
      <Popover
        open={open}
        onOpenChange={(next) => {
          clearTimeout(timer.current);
          setOpen(next);
        }}
      >
        <PopoverTrigger asChild {...hover}>
          <button
            type="button"
            aria-label={`More about ${label}`}
            className={cn(
              "relative inline-flex size-6 shrink-0 items-center justify-center rounded-full align-middle text-muted-foreground outline-none",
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
