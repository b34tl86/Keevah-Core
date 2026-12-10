import { CheckIcon, ChevronDownIcon, SearchIcon, XIcon } from "lucide-react";
import { useId, useMemo, useState } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { foldText } from "@/hooks/use-list-controls";

/** Someone who can be picked. `id` is unique across every group. */
export interface PickablePerson {
  id: string;
  name: string;
  email: string;
}
export interface PickerGroup {
  label: string;
  people: PickablePerson[];
}

/**
 * Pick several people from a dropdown: a find box and a ticked list in a popover, in groups (members, then the staff
 * directory), the picks shown as removable tags under the button. Stays one line tall however many people there are.
 * The group names show only when there is more than one group to tell apart.
 */
export function MemberPicker({
  groups,
  picked,
  onChange,
  labelId,
  note,
}: {
  groups: PickerGroup[];
  picked: string[];
  onChange: (picked: string[]) => void;
  /** The "Send to" label, so the button is named by it. */
  labelId: string;
  /** One line under the list, such as who was left out and why. */
  note?: string;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [find, setFind] = useState("");
  const everyone = useMemo(() => groups.flatMap((g) => g.people), [groups]);
  const chosen = picked.flatMap((pid) => everyone.find((p) => p.id === pid) ?? []);
  const named = groups.filter((g) => g.people.length > 0).length > 1;
  const shown = useMemo(() => {
    const q = foldText(find.trim());
    return groups
      .map((g) => ({ ...g, people: q ? g.people.filter((p) => foldText(`${p.name} ${p.email}`).includes(q)) : g.people }))
      .filter((g) => g.people.length > 0);
  }, [groups, find]);
  const toggle = (pid: string) => onChange(picked.includes(pid) ? picked.filter((x) => x !== pid) : [...picked, pid]);
  const summary =
    chosen.length === 0 ? "Choose members" : chosen.length === 1 ? chosen[0]!.name : `${chosen.length} people chosen`;

  return (
    <div className="grid gap-2">
      <Popover
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (!next) setFind("");
        }}
      >
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            role="combobox"
            aria-expanded={open}
            aria-controls={`${id}-list`}
            aria-labelledby={`${labelId} ${id}-summary`}
            className="h-11 w-full justify-between font-normal sm:h-9"
          >
            <span id={`${id}-summary`} className={cn("truncate", chosen.length === 0 && "text-muted-foreground")}>
              {summary}
            </span>
            <ChevronDownIcon className="size-4 shrink-0 opacity-60" aria-hidden="true" />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-(--radix-popover-trigger-width) min-w-64 p-0">
          <div className="relative border-b p-2">
            <SearchIcon
              aria-hidden="true"
              className="pointer-events-none absolute start-4.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              type="search"
              aria-label="Find a member"
              placeholder="Find by name or email"
              value={find}
              onChange={(e) => setFind(e.target.value)}
              className="ps-8 text-base sm:text-sm"
              autoComplete="off"
            />
          </div>
          <div id={`${id}-list`} className="max-h-64 overflow-y-auto p-1">
            {shown.length === 0 && <p className="px-3 py-6 text-center text-sm text-muted-foreground">No one matches.</p>}
            {shown.map((group, g) => (
              <div key={group.label}>
                {named && (
                  <p
                    id={`${id}-group-${g}`}
                    className={cn("px-2 pb-1 text-xs font-medium text-muted-foreground", g > 0 ? "pt-3" : "pt-1")}
                  >
                    {group.label}
                  </p>
                )}
                <ul
                  aria-label={named ? undefined : group.label}
                  aria-labelledby={named ? `${id}-group-${g}` : undefined}
                >
                  {group.people.map((person) => {
                    const on = picked.includes(person.id);
                    return (
                      <li key={person.id}>
                        <button
                          type="button"
                          role="checkbox"
                          aria-checked={on}
                          onClick={() => toggle(person.id)}
                          className="flex min-h-11 w-full items-center gap-3 rounded-md px-2 py-1.5 text-start outline-none hover:bg-accent focus-visible:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-0"
                        >
                          <span
                            aria-hidden="true"
                            className={cn(
                              "flex size-4 shrink-0 items-center justify-center rounded-[4px] border",
                              on ? "border-primary bg-primary text-primary-foreground" : "border-input",
                            )}
                          >
                            {on && <CheckIcon className="size-3.5" />}
                          </span>
                          <span className="grid min-w-0">
                            <span className="truncate text-sm font-medium">{person.name}</span>
                            <span className="truncate text-xs text-muted-foreground">{person.email}</span>
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </div>
          {note && <p className="border-t px-3 py-2 text-xs text-muted-foreground">{note}</p>}
          {chosen.length > 0 && (
            <div className="flex items-center justify-between gap-2 border-t p-2 text-sm">
              <span className="text-muted-foreground">{chosen.length} chosen</span>
              <Button type="button" variant="ghost" size="sm" onClick={() => onChange([])}>
                Clear
              </Button>
            </div>
          )}
        </PopoverContent>
      </Popover>
      {chosen.length > 0 && (
        <ul aria-label="Chosen members" className="flex flex-wrap gap-1.5">
          {chosen.map((person) => (
            <li
              key={person.id}
              className="inline-flex max-w-full items-center gap-1 rounded-full border bg-muted ps-2.5 text-sm"
              title={person.email}
            >
              <span className="truncate">{person.name}</span>
              <button
                type="button"
                aria-label={`Remove ${person.name}`}
                onClick={() => toggle(person.id)}
                className="relative inline-flex size-6 items-center justify-center rounded-full text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 pointer-coarse:after:absolute pointer-coarse:after:-inset-2.5"
              >
                <XIcon className="size-3.5" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
