import { CalendarDaysIcon, ChevronDownIcon } from "lucide-react";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover";
import { Calendar } from "./DateRangePicker";
import { describePeriod, isPreset, type PeriodParams, type Preset } from "./period";

const QUICK: { range: Preset; label: string }[] = [
  { range: "today", label: "Today" },
  { range: "yesterday", label: "Yesterday" },
  { range: "7d", label: "7 days" },
  { range: "30d", label: "30 days" },
];

/**
 * Phones: the dashboard's one period control. A menu of the four quick dates and "Dates…", which opens the
 * calendar under the trigger; the trigger names the current period, and focus returns to it afterwards.
 */
export function PeriodMenu({ value, onChange }: { value: PeriodParams; onChange: (period: PeriodParams) => void }) {
  const [calendar, setCalendar] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  // The calendar opens once the menu has closed and handed focus back, or that hand-back would dismiss it.
  const wantDates = useRef(false);
  const chosen = isPreset(value) ? null : value;
  return (
    <Popover open={calendar} onOpenChange={setCalendar}>
      <PopoverAnchor asChild>
        <div className="basis-full">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button ref={trigger} variant="outline" className="h-11 w-full min-w-0 justify-between">
                <span className="flex min-w-0 items-center gap-2">
                  <CalendarDaysIcon data-icon="inline-start" aria-hidden="true" />
                  <span className="truncate">{describePeriod(value)}</span>
                </span>
                <ChevronDownIcon data-icon="inline-end" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent
              align="start"
              className="min-w-56"
              onCloseAutoFocus={(e) => {
                if (!wantDates.current) return;
                wantDates.current = false;
                e.preventDefault();
                setCalendar(true);
              }}
            >
              <DropdownMenuRadioGroup
                value={isPreset(value) ? value.range : ""}
                onValueChange={(range) => onChange({ range: range as Preset })}
              >
                {QUICK.map(({ range, label }) => (
                  <DropdownMenuRadioItem key={range} value={range} className="min-h-11">
                    {label}
                  </DropdownMenuRadioItem>
                ))}
              </DropdownMenuRadioGroup>
              <DropdownMenuSeparator />
              <DropdownMenuItem className="min-h-11" onSelect={() => {
                  wantDates.current = true;
                }}>
                Dates…
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </PopoverAnchor>
      <PopoverContent
        aria-label="Choose dates"
        align="start"
        className="w-auto max-w-[calc(100vw-2rem)]"
        onCloseAutoFocus={(e) => {
          e.preventDefault();
          trigger.current?.focus();
        }}
      >
        {calendar && (
          <Calendar
            initial={chosen}
            onDone={(period) => {
              setCalendar(false);
              onChange(period);
            }}
          />
        )}
      </PopoverContent>
    </Popover>
  );
}
