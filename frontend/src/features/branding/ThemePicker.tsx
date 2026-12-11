// Settings → Branding → Theme (#22): the six themes as radio swatches, each a light and a dark chip in the theme's
// own colours. Native radios, so it's one tab stop and the arrow keys move the choice; the choice shows in the
// preview at once and is applied only on Save.
import { CheckIcon } from "lucide-react";
import { useId } from "react";
import { cn } from "cn";
import { THEME_KEYS, THEMES, type ThemeKey } from "@/theme/themes";

export function ThemePicker({ value, saved, onChange }: { value: string; saved: string; onChange: (theme: ThemeKey) => void }) {
  const id = useId();
  return (
    <fieldset role="radiogroup" aria-labelledby={`${id}-legend`} className="min-w-0">
      <legend id={`${id}-legend`} className="sr-only">
        Theme
      </legend>
      <div className="grid grid-cols-2 gap-3 @min-[30rem]:grid-cols-3">
        {THEME_KEYS.map((key) => {
          const theme = THEMES[key];
          const nameId = `${id}-${key}`;
          const inUse = key === saved;
          return (
            <label
              key={key}
              className={cn(
                "group/swatch relative flex min-w-0 cursor-pointer flex-col gap-2 rounded-lg border bg-card p-2 text-card-foreground transition-colors hover:bg-muted",
                "has-checked:border-primary has-checked:ring-1 has-checked:ring-primary",
                "has-focus-visible:border-ring has-focus-visible:ring-3 has-focus-visible:ring-ring/50",
              )}
            >
              <input
                type="radio"
                name={`${id}-theme`}
                value={key}
                checked={value === key}
                onChange={() => onChange(key)}
                className="sr-only"
                aria-labelledby={nameId}
                aria-describedby={inUse ? `${nameId}-in-use` : undefined}
              />
              <span aria-hidden="true" className="flex gap-1.5">
                <Chip mode="light" colours={theme.light} />
                <Chip mode="dark" colours={theme.dark} />
              </span>
              <span className="flex min-h-5 items-center gap-1.5 text-sm">
                {/* The choice is marked by a tick and weight as well as the border, never by colour alone. */}
                <CheckIcon aria-hidden="true" className="hidden size-4 shrink-0 group-has-checked/swatch:block" />
                <span id={nameId} className="min-w-0 truncate group-has-checked/swatch:font-semibold">
                  {theme.label}
                </span>
                {inUse && (
                  <span id={`${nameId}-in-use`} className="ms-auto shrink-0 text-xs text-muted-foreground">
                    In use
                  </span>
                )}
              </span>
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

/** A small screen in one mode: the sidebar, a card with a line of text, and a button in the theme's primary. */
function Chip({ mode, colours }: { mode: "light" | "dark"; colours: Record<string, string> }) {
  return (
    <span
      data-chip={mode}
      className="flex h-12 min-w-0 flex-1 overflow-hidden rounded-md border"
      style={{ backgroundColor: colours.background, borderColor: colours.border }}
    >
      <span className="w-1/4 shrink-0" style={{ backgroundColor: colours.sidebar }} />
      <span className="flex min-w-0 flex-1 flex-col justify-center gap-1 p-1.5">
        <span className="h-1.5 w-4/5 rounded-full" style={{ backgroundColor: colours.foreground }} />
        <span className="h-1.5 w-3/5 rounded-full" style={{ backgroundColor: colours["muted-foreground"] }} />
        <span className="h-2.5 w-1/2 rounded-sm" style={{ backgroundColor: colours.primary }} />
      </span>
    </span>
  );
}
