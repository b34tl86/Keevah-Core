// The settings search: a combobox over the list of settings. Loaded only when first opened (SettingsSearch.tsx),
// so the list stays out of the first download.
import { SearchIcon } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useLocation, useNavigate } from "react-router";
import { cn } from "cn";
import { useUser } from "@/auth/auth";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { canAny } from "@/lib/capabilities";
import { SETTINGS } from "./index";
import { searchSettings, settingHref, tenantInView, whereItLives, type Setting } from "./search";

const plural = (n: number) => `${n} ${n === 1 ? "setting" : "settings"} found`;

export default function SearchDialog({ onClose, initialQuery = "" }: { onClose: () => void; initialQuery?: string }) {
  const user = useUser();
  const navigate = useNavigate();
  const { pathname, search } = useLocation();
  const [query, setQuery] = useState(initialQuery);
  const [active, setActive] = useState(0);
  const listRef = useRef<HTMLUListElement>(null);
  // Esc gives focus back to what had it (the Settings menu's box, or wherever Ctrl+K was pressed). Radix would
  // only return it to a DialogTrigger, which this has none of. Once a setting is picked, focus belongs to it instead.
  const [returnTo] = useState(() => document.activeElement);
  const picked = useRef(false);
  const listId = useId();
  const optionId = (i: number) => `${listId}-option-${i}`;

  const results = useMemo(() => searchSettings(SETTINGS, query, user), [query, user]);
  const typed = query.trim();
  const open = results.length > 0;
  const status = !typed ? "" : open ? plural(results.length) : `No settings match ‘${typed}’`;

  // The active option stays in view as the arrow keys move through a long list.
  useEffect(() => {
    listRef.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const pick = (setting: Setting) => {
    picked.current = true;
    const tenantId = user.is_super_admin ? tenantInView(pathname, search) : null;
    onClose();
    void navigate(settingHref(setting, tenantId));
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (!open) return;
    const last = results.length - 1;
    if (event.key === "ArrowDown") setActive((i) => (i >= last ? 0 : i + 1));
    else if (event.key === "ArrowUp") setActive((i) => (i <= 0 ? last : i - 1));
    else if (event.key === "Enter") pick(results[Math.min(active, last)]!);
    else return;
    event.preventDefault();
  };

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent
        showCloseButton={false}
        className="top-[max(1rem,10vh)] translate-y-0 gap-0 overflow-hidden p-0 sm:max-w-xl"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (!picked.current && returnTo instanceof HTMLElement && returnTo.isConnected) returnTo.focus();
        }}
      >
        <DialogTitle className="sr-only">Search settings</DialogTitle>
        <DialogDescription className="sr-only">
          Type a setting&apos;s name or what it&apos;s for. Use the up and down arrows to choose, and Enter to open it.
        </DialogDescription>
        <div className="flex items-center gap-2 border-b px-3">
          <SearchIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <Input
            role="combobox"
            aria-label="Search settings"
            aria-autocomplete="list"
            aria-expanded={open}
            aria-controls={open ? listId : undefined}
            aria-activedescendant={open ? optionId(Math.min(active, results.length - 1)) : undefined}
            autoComplete="off"
            spellCheck={false}
            placeholder="Search settings"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
            }}
            onKeyDown={onKeyDown}
            // The dialog's own frame is the edge; a second ring inside it would only crowd the field.
            className="h-12 border-0 bg-transparent px-0 shadow-none focus-visible:ring-0 dark:bg-transparent"
          />
          <kbd className="hidden shrink-0 rounded border px-1.5 py-0.5 font-mono text-xs text-muted-foreground sm:inline">
            Esc
          </kbd>
        </div>

        {open ? (
          <ul ref={listRef} id={listId} role="listbox" aria-label="Settings" className="max-h-[min(60vh,28rem)] overflow-y-auto p-1.5">
            {results.map((setting, i) => {
              const selected = i === Math.min(active, results.length - 1);
              return (
                <li
                  key={`${setting.path}#${setting.id ?? ""}:${setting.label}`}
                  id={optionId(i)}
                  data-index={i}
                  role="option"
                  aria-selected={selected}
                  onClick={() => pick(setting)}
                  onMouseMove={() => i !== active && setActive(i)}
                  className={cn(
                    "flex min-h-11 cursor-pointer flex-col justify-center gap-0.5 rounded-md px-3 py-2 sm:min-h-0",
                    selected && "bg-muted shadow-[inset_3px_0_0_var(--wayfinding)]",
                  )}
                >
                  <span className="text-sm font-medium [overflow-wrap:anywhere]">{setting.label}</span>
                  <span className="sr-only">, in </span>
                  <span className="text-xs text-muted-foreground">{whereItLives(setting)}</span>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="px-4 py-6 text-center text-sm text-muted-foreground" aria-hidden={!!typed || undefined}>
            {typed
              ? status
              : `Type a setting's name or what it's for, such as ${canAny(user, ["settings.view"]) ? "“voice” or “opening hours”" : "“password” or “two-step”"}.`}
          </p>
        )}
        {/* Said, not shown: the count as it changes, and that nothing matches (shown above too). */}
        <p role="status" className="sr-only">
          {status}
        </p>
      </DialogContent>
    </Dialog>
  );
}
