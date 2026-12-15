import { useEffect, useState } from "react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

/** What each key does on the reception view. T and F press the button on the call at the top of the list. */
export const SHORTCUTS = [
  { key: "T", does: "Take the top call", action: "take" },
  { key: "F", does: "Send the top call to the fallback (not offered when it is your own extension)", action: "fallback" },
  { key: "?", does: "Show this list", action: null },
] as const;

/** True while the person is typing, or a dialog, menu or the big screen is open: a shortcut must never fire then. */
export function typingOrBusy(target: EventTarget | null, doc: Document = document): boolean {
  const el = target instanceof HTMLElement ? target : null;
  if (el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName))) return true;
  return doc.querySelector("[role=dialog], [role=alertdialog], [role=menu], [aria-label='Big screen']") !== null;
}

/** The action a key press asks for, or null when it asks for nothing (a modifier is held, or it isn't one of ours). */
export function shortcutFor(event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "repeat">) {
  if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return null;
  return SHORTCUTS.find((s) => s.key.toLowerCase() === event.key.toLowerCase()) ?? null;
}

/** Press the button for `action` on the call at the top of the list. Returns whether it was pressed. */
export function pressOnTopCall(action: string, root: ParentNode = document): boolean {
  // Only the top call: a shortcut never reaches past a call that can't do it to one further down the list.
  const button = root.querySelector("[data-call]")?.querySelector<HTMLButtonElement>(`[data-action="${action}"]`);
  if (!button || button.disabled) return false;
  button.click();
  return true;
}

/** Keyboard shortcuts for the reception view; `onHelp` opens the list. */
export function useReceptionShortcuts(onHelp: () => void) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const found = shortcutFor(event);
      if (!found || typingOrBusy(event.target)) return;
      event.preventDefault();
      if (found.action === null) onHelp();
      else pressOnTopCall(found.action);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onHelp]);
}

export function ShortcutHelp({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Keyboard shortcuts</DialogTitle>
          <DialogDescription>They work on this page, and only when you aren't typing in a field.</DialogDescription>
        </DialogHeader>
        <dl className="grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-2.5 text-sm">
          {SHORTCUTS.map((s) => (
            <div key={s.key} className="contents">
              <dt>
                <kbd className="inline-flex min-w-7 justify-center rounded border bg-muted px-1.5 py-0.5 font-mono text-xs">
                  {s.key}
                </kbd>
              </dt>
              <dd>{s.does}</dd>
            </div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  );
}

/** For the page header: lets someone discover the list without knowing the key. */
export function useShortcutHelp() {
  const [open, setOpen] = useState(false);
  return { open, setOpen, show: () => setOpen(true) };
}
