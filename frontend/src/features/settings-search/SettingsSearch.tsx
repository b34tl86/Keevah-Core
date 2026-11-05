// The two ways into the settings search: the box at the top of the Settings menu, and Ctrl+K (⌘K) on any page.
// Both are tiny; the dialog, with the list of settings, is downloaded the first time either is used.
import { SearchIcon } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useState, type KeyboardEvent } from "react";

const SearchDialog = lazy(() => import("./SearchDialog"));

const SHORTCUTS = "Control+K Meta+K";

const onMac = () => /Mac|iPhone|iPad/.test(navigator.userAgent);

/** The dialog while it's open (and only then), and a way to open it with some text already typed. */
function useSearchDialog() {
  const [typed, setTyped] = useState<string | null>(null);
  const open = useCallback((initial = "") => setTyped(initial), []);
  const dialog =
    typed === null ? null : (
      <Suspense fallback={null}>
        <SearchDialog initialQuery={typed} onClose={() => setTyped(null)} />
      </Suspense>
    );
  return { open, dialog };
}

/** Looks like a search field; a click, Enter, or the first letter typed on it opens the search. */
export function SettingsSearchBox() {
  const { open, dialog } = useSearchDialog();
  const startWithKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key.length !== 1 || event.key === " " || event.ctrlKey || event.metaKey || event.altKey) return;
    event.preventDefault();
    open(event.key);
  };
  return (
    <>
      <button
        type="button"
        aria-haspopup="dialog"
        aria-keyshortcuts={SHORTCUTS}
        onClick={() => open()}
        onKeyDown={startWithKey}
        className="flex h-11 w-full items-center gap-2 rounded-lg border border-input bg-card px-3 text-sm text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 lg:h-9 dark:bg-input/30"
      >
        <SearchIcon className="size-4 shrink-0" aria-hidden="true" />
        <span className="flex-1 truncate text-left">Search settings</span>
        <kbd aria-hidden="true" className="hidden shrink-0 rounded border bg-muted px-1.5 font-mono text-xs sm:inline">
          {onMac() ? "⌘K" : "Ctrl K"}
        </kbd>
      </button>
      {dialog}
    </>
  );
}

/** Ctrl+K (⌘K on a Mac) anywhere in the dashboard, unless a dialog is already open. */
export function SettingsSearchShortcut() {
  const { open, dialog } = useSearchDialog();
  useEffect(() => {
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key.toLowerCase() !== "k" || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
      // The browser's own Ctrl+K (its search bar) would take the key otherwise.
      event.preventDefault();
      // The search itself, or another dialog the person is in the middle of.
      if (document.querySelector("[role='dialog'], [role='alertdialog']")) return;
      open();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);
  return dialog;
}
