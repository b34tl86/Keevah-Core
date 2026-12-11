import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { MoreVerticalIcon, type LucideIcon } from "lucide-react";
import { cn } from "cn";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";

export type RowAction = {
  label: string;
  icon: LucideIcon;
  /** A plain link (tel:, mailto:). */
  href?: string;
  /** A route in the app, rendered as a router Link. */
  to?: string;
  /** Receives the row's actions menu button, from the menu or the swipe, to return focus to. */
  onSelect?: (trigger: HTMLElement | null) => void;
  disabled?: boolean;
  destructive?: boolean;
  /** The action opens a dialog: the menu leaves focus to it instead of returning it to the menu button. */
  dialog?: boolean;
};

const SIZE = 44; // px: one action button, and the tap-target minimum
const THRESHOLD = 64; // px of drag that counts as a swipe
const SLIDE_MS = 150; // the slide back, as the transition below
const TAP = 8; // px of movement under which it's a tap

const isRtl = (el: HTMLElement) => (el.closest("[dir]")?.getAttribute("dir") ?? document.documentElement.dir) === "rtl";

/**
 * A list row whose actions a touch swipe toward the inline end reveals (a drag left in LTR, right in RTL), and which
 * also has an actions menu button. `children` is the row's content and keeps its own link; a tap isn't a swipe.
 */
export function SwipeRow({ name, actions, children, className, swipe = true }: {
  name: string;
  actions: RowAction[];
  children: ReactNode;
  className?: string;
  /** False: a touch drag does nothing, and the menu button still lists every action. */
  swipe?: boolean;
}) {
  const trigger = useRef<HTMLButtonElement>(null);
  const handOff = useRef(false); // an item opened a dialog, which keeps focus
  const ref = useRef<HTMLLIElement>(null);
  const start = useRef<{ x: number; y: number } | null>(null);
  const [open, setOpen] = useState(false);
  const [rtl, setRtl] = useState(false); // read when a touch starts, so it follows the page's direction
  const [drag, setDrag] = useState<number | null>(null); // px toward the inline end while a finger is down
  const width = actions.length * SIZE;
  const active = open || drag !== null;
  // The actions stay mounted (and the row clipped) through the slide back, so the strip is never blank.
  const [settling, setSettling] = useState(false);
  if (active && !settling) setSettling(true);

  useEffect(() => {
    if (active || !settling) return;
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const timer = setTimeout(() => setSettling(false), reduced ? 0 : SLIDE_MS);
    return () => clearTimeout(timer);
  }, [active, settling]);

  useEffect(() => {
    if (!open) return;
    const outside = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const escape = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  if (actions.length === 0) return <li className={className}>{children}</li>;

  // Distance moved toward the inline end: a drag left in LTR, right in RTL.
  const toward = (dx: number) => (rtl ? dx : -dx);
  const reset = () => {
    start.current = null;
    setDrag(null);
  };

  const shift = drag !== null ? Math.min(Math.max((open ? width : 0) + drag, 0), width) : open ? width : 0;
  const sign = rtl ? 1 : -1;
  const actionClass = "flex size-11 items-center justify-center bg-accent text-accent-foreground disabled:opacity-50";

  return (
    <li
      ref={ref}
      className={cn("relative", (active || settling) && "overflow-hidden", className)}
      onPointerDown={(e) => {
        if (!swipe || e.pointerType === "mouse") return;
        start.current = { x: e.clientX, y: e.clientY };
        setRtl(isRtl(e.currentTarget));
      }}
      onPointerMove={(e) => {
        if (!start.current) return;
        const dx = e.clientX - start.current.x;
        const dy = e.clientY - start.current.y;
        if (Math.abs(dx) > TAP && Math.abs(dx) > 2 * Math.abs(dy)) setDrag(toward(dx));
      }}
      onPointerUp={(e) => {
        if (!start.current) return;
        const dx = e.clientX - start.current.x;
        const dy = e.clientY - start.current.y;
        if (Math.abs(dx) > THRESHOLD && Math.abs(dx) > 2 * Math.abs(dy)) setOpen(toward(dx) > 0);
        reset();
      }}
      onPointerCancel={reset}
    >
      {swipe && (active || settling) && (
        <div className="absolute inset-y-0 end-0 flex" style={{ width }}>
          {actions.map((a) =>
            a.href ? (
              <a key={a.label} href={a.href} aria-label={a.label} title={a.label} className={actionClass}>
                <a.icon className="size-5" aria-hidden="true" />
              </a>
            ) : a.to ? (
              <Link key={a.label} to={a.to} aria-label={a.label} title={a.label} className={actionClass}>
                <a.icon className="size-5" aria-hidden="true" />
              </Link>
            ) : (
              <button
                key={a.label}
                type="button"
                aria-label={a.label}
                title={a.label}
                disabled={a.disabled}
                onClick={() => {
                  setOpen(false);
                  a.onSelect?.(trigger.current);
                }}
                className={actionClass}
              >
                <a.icon className="size-5" aria-hidden="true" />
              </button>
            ),
          )}
        </div>
      )}
      <div
        className={cn(
          "relative flex items-center bg-card touch-pan-y",
          drag === null && "transition-transform duration-150 motion-reduce:transition-none",
        )}
        style={{ transform: `translateX(${sign * shift}px)` }}
      >
        <div className="min-w-0 flex-1">{children}</div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              ref={trigger}
              type="button"
              aria-label={`Actions for ${name}`}
              className="flex size-11 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-accent-foreground"
            >
              <MoreVerticalIcon className="size-5" aria-hidden="true" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="end"
            className="w-auto min-w-44"
            onCloseAutoFocus={(event) => {
              if (!handOff.current) return;
              handOff.current = false;
              event.preventDefault();
            }}
          >
            {actions.map((a) =>
              a.href ? (
                <DropdownMenuItem key={a.label} asChild disabled={a.disabled} className="min-h-11">
                  <a href={a.href}>
                    <a.icon aria-hidden="true" />
                    {a.label}
                  </a>
                </DropdownMenuItem>
              ) : a.to ? (
                <DropdownMenuItem key={a.label} asChild disabled={a.disabled} className="min-h-11">
                  <Link to={a.to}>
                    <a.icon aria-hidden="true" />
                    {a.label}
                  </Link>
                </DropdownMenuItem>
              ) : (
                <DropdownMenuItem
                  key={a.label}
                  disabled={a.disabled}
                  variant={a.destructive ? "destructive" : "default"}
                  onSelect={() => {
                    if (a.dialog) handOff.current = true;
                    a.onSelect?.(trigger.current);
                  }}
                  className="min-h-11"
                >
                  <a.icon aria-hidden="true" />
                  {a.label}
                </DropdownMenuItem>
              ),
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </li>
  );
}
