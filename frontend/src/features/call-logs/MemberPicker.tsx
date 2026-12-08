import { CheckIcon, ChevronDownIcon, SearchIcon, XIcon } from "lucide-react";
import { useId, useMemo, useState } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { foldText } from "@/hooks/use-list-controls";
import type { ShareRecipient } from "./api";

/**
 * Pick several members from a dropdown: a find box and a ticked list in a popover, the picks shown as removable tags
 * under the button. Stays one line tall however many members the organisation has.
 */
export function MemberPicker({
  people,
  picked,
  onChange,
  labelId,
}: {
  people: ShareRecipient[];
  picked: number[];
  onChange: (picked: number[]) => void;
  /** The "Send to" label, so the button is named by it. */
  labelId: string;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [find, setFind] = useState("");
  const chosen = people.filter((p) => picked.includes(p.user_id));
  const shown = useMemo(() => {
    const q = foldText(find.trim());
    return q ? people.filter((p) => foldText(`${p.name} ${p.email}`).includes(q)) : people;
  }, [people, find]);
  const toggle = (uid: number) => onChange(picked.includes(uid) ? picked.filter((x) => x !== uid) : [...picked, uid]);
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
          <ul id={`${id}-list`} aria-label="Members" className="max-h-64 overflow-y-auto p-1">
            {shown.length === 0 && <li className="px-3 py-6 text-center text-sm text-muted-foreground">No one matches.</li>}
            {shown.map((person) => {
              const on = picked.includes(person.user_id);
              return (
                <li key={person.user_id}>
                  <button
                    type="button"
                    role="checkbox"
                    aria-checked={on}
                    onClick={() => toggle(person.user_id)}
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
              key={person.user_id}
              className="inline-flex max-w-full items-center gap-1 rounded-full border bg-muted ps-2.5 text-sm"
              title={person.email}
            >
              <span className="truncate">{person.name}</span>
              <button
                type="button"
                aria-label={`Remove ${person.name}`}
                onClick={() => toggle(person.user_id)}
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
