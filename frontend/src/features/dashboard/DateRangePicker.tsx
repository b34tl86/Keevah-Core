import { CalendarDaysIcon, ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import { useId, useState } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  daysBetween,
  describePeriod,
  isoDate,
  isPreset,
  MAX_DAYS,
  parseIsoDate,
  startOfDay,
  type PeriodParams,
  type Preset,
} from "./period";

const QUICK: { range: Preset; label: string }[] = [
  { range: "today", label: "Today" },
  { range: "yesterday", label: "Yesterday" },
  { range: "7d", label: "7 days" },
  { range: "30d", label: "30 days" },
];
const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];
const monthTitle = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric" });
const dayName = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric" });

/** "31/02/2026" -> null (not a real date); "05/03/2026" -> 5 March 2026. */
function parseTyped(value: string): Date | null {
  const match = /^\s*(\d{1,2})\/(\d{1,2})\/(\d{4})\s*$/.exec(value);
  if (!match) return null;
  return parseIsoDate(`${match[3]}-${match[2]!.padStart(2, "0")}-${match[1]!.padStart(2, "0")}`);
}

function typed(date: Date | null): string {
  if (!date) return "";
  return `${String(date.getDate()).padStart(2, "0")}/${String(date.getMonth() + 1).padStart(2, "0")}/${date.getFullYear()}`;
}

const addMonths = (month: Date, n: number) => new Date(month.getFullYear(), month.getMonth() + n, 1);

/** A button in the dashboard header's controls: a 44px target sharing its row on phones, the usual size from 640px. */
export const HEADER_CONTROL = "h-11 flex-1 sm:h-8 sm:flex-none";

/**
 * Quick ranges, and a calendar for one date or a range (typed dates work too). Future days can't be chosen.
 * On phones its two parts join the header's own row of controls: the quick dates take a row of their own, and the
 * calendar shares the next with the page's action. Every control there is at least 44px tall.
 */
export function DateRangePicker({ value, onChange }: { value: PeriodParams; onChange: (period: PeriodParams) => void }) {
  const [open, setOpen] = useState(false);
  const chosen = isPreset(value) ? null : value;
  return (
    <div className="contents sm:flex sm:flex-wrap sm:items-center sm:gap-2">
      <div role="group" aria-label="Quick dates" className="flex basis-full overflow-hidden rounded-lg border bg-card sm:basis-auto">
        {QUICK.map(({ range, label }) => {
          const on = isPreset(value) && value.range === range;
          return (
            <button
              key={range}
              type="button"
              aria-pressed={on}
              onClick={() => onChange({ range })}
              className={cn(
                "min-h-11 flex-1 px-3 py-1.5 text-sm transition-colors sm:min-h-0 sm:flex-none",
                "focus-visible:relative focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
                on ? "bg-primary font-semibold text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              {label}
            </button>
          );
        })}
      </div>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button
            variant="outline"
            aria-label={chosen ? `Choose dates: ${describePeriod(chosen)}` : "Choose dates"}
            className={cn(HEADER_CONTROL, "min-w-0", chosen && "border-foreground font-semibold")}
          >
            <CalendarDaysIcon data-icon="inline-start" aria-hidden="true" />
            {/* A long range shortens rather than pushing the action onto a third row; its name says it in full. */}
            <span className="truncate">{chosen ? describePeriod(chosen) : "Dates"}</span>
          </Button>
        </PopoverTrigger>
        <PopoverContent aria-label="Choose dates" className="w-auto max-w-[calc(100vw-2rem)]">
          {open && (
            <Calendar
              initial={chosen}
              onDone={(period) => {
                setOpen(false);
                onChange(period);
              }}
            />
          )}
        </PopoverContent>
      </Popover>
    </div>
  );
}

export function Calendar({
  initial,
  onDone,
}: {
  initial: { from: string; to: string } | null;
  onDone: (period: PeriodParams) => void;
}) {
  const id = useId();
  const [today] = useState(() => startOfDay(new Date())); // fixed while the calendar is open
  const [fromText, setFromText] = useState(typed(initial ? parseIsoDate(initial.from) : null));
  const [toText, setToText] = useState(typed(initial ? parseIsoDate(initial.to) : null));
  const [single, setSingle] = useState(false);
  const [errors, setErrors] = useState<{ from?: string; to?: string }>({});
  const [month, setMonth] = useState(() => {
    const anchor = (initial && parseIsoDate(initial.to)) || today;
    return new Date(anchor.getFullYear(), anchor.getMonth(), 1);
  });

  const start = parseTyped(fromText);
  const end = parseTyped(toText);

  const pick = (day: Date) => {
    setErrors({});
    if (single || !start || end || day < start) {
      setFromText(typed(day));
      setToText(single ? typed(day) : "");
      return;
    }
    setToText(typed(day));
  };

  const show = () => {
    const problems: { from?: string; to?: string } = {};
    const from = parseTyped(fromText);
    const to = parseTyped(toText || fromText);
    if (!from) problems.from = fromText.trim() ? "Enter a real date." : "Choose the first day.";
    else if (from > today) problems.from = "That's in the future.";
    if (!to) problems.to = "Enter a real date.";
    else if (to > today) problems.to = "That's in the future.";
    else if (from && to < from) problems.to = "The last day can't be before the first.";
    else if (from && daysBetween(from, to) > MAX_DAYS) problems.from = `Choose at most ${MAX_DAYS} days.`;
    setErrors(problems);
    if (problems.from || problems.to || !from || !to) return;
    onDone({ from: isoDate(from), to: isoDate(to) });
  };

  const thisMonth = () => onDone({ from: isoDate(new Date(today.getFullYear(), today.getMonth(), 1)), to: isoDate(today) });
  const lastMonth = () => {
    const first = new Date(today.getFullYear(), today.getMonth() - 1, 1);
    const last = new Date(today.getFullYear(), today.getMonth(), 0);
    onDone({ from: isoDate(first), to: isoDate(last) });
  };

  const latest = new Date(today.getFullYear(), today.getMonth(), 1);
  return (
    <div className="grid gap-4 sm:grid-cols-[9rem_auto]">
      <div className="flex flex-wrap gap-1 sm:flex-col sm:border-r sm:pr-3">
        <Button type="button" variant="ghost" size="sm" className="justify-start" onClick={thisMonth}>
          This month
        </Button>
        <Button type="button" variant="ghost" size="sm" className="justify-start" onClick={lastMonth}>
          Last month
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-pressed={single}
          className={cn("justify-start", single && "bg-muted font-semibold")}
          onClick={() => setSingle((s) => !s)}
        >
          A single date
        </Button>
      </div>

      <div className="grid gap-3">
        <div className="flex items-center justify-between">
          <Button type="button" variant="ghost" size="icon-sm" aria-label="Earlier months" onClick={() => setMonth((m) => addMonths(m, -1))}>
            <ChevronLeftIcon aria-hidden="true" />
          </Button>
          <p className="text-xs text-muted-foreground">
            {single ? "Click one day." : "Click the first day, then the last."}
          </p>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Later months"
            disabled={month >= latest}
            onClick={() => setMonth((m) => addMonths(m, 1))}
          >
            <ChevronRightIcon aria-hidden="true" />
          </Button>
        </div>
        <div className="flex flex-col gap-4 sm:flex-row">
          {[addMonths(month, -1), month].map((m) => (
            <Month key={m.getTime()} month={m} today={today} start={start} end={end} onPick={pick} />
          ))}
        </div>
        <div className="flex flex-wrap items-start gap-3">
          <DateField id={`${id}-from`} label="From" value={fromText} error={errors.from} onChange={setFromText} />
          <DateField id={`${id}-to`} label="To" value={toText} error={errors.to} onChange={setToText} />
          <Button type="button" className="mt-5 ml-auto" onClick={show}>
            Show
          </Button>
        </div>
      </div>
    </div>
  );
}

function DateField({ id, label, value, error, onChange }: {
  id: string;
  label: string;
  value: string;
  error?: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="grid gap-1">
      <label htmlFor={id} className="text-xs font-medium">
        {label}
      </label>
      <Input
        id={id}
        value={value}
        placeholder="dd/mm/yyyy"
        inputMode="numeric"
        autoComplete="off"
        aria-invalid={!!error}
        aria-describedby={error ? `${id}-error` : undefined}
        onChange={(e) => onChange(e.target.value)}
        className="w-32 tabular-nums"
      />
      {error && (
        <p id={`${id}-error`} className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

function Month({ month, today, start, end, onPick }: {
  month: Date;
  today: Date;
  start: Date | null;
  end: Date | null;
  onPick: (day: Date) => void;
}) {
  const lead = (month.getDay() + 6) % 7; // weeks start on Monday
  const days = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  return (
    <div>
      <p className="mb-2 text-center text-sm font-semibold">{monthTitle.format(month)}</p>
      <div className="grid grid-cols-7 gap-y-0.5 text-center text-xs tabular-nums">
        {WEEKDAYS.map((d) => (
          <span key={d} aria-hidden="true" className="pb-1 text-muted-foreground">
            {d}
          </span>
        ))}
        {Array.from({ length: lead }, (_, i) => (
          <span key={`lead-${i}`} />
        ))}
        {Array.from({ length: days }, (_, i) => {
          const day = new Date(month.getFullYear(), month.getMonth(), i + 1);
          const isEnd = (start && +day === +start) || (end && +day === +end);
          const inRange = start && end && day > start && day < end;
          const isToday = +day === +today;
          return (
            <button
              key={i}
              type="button"
              aria-label={dayName.format(day)}
              aria-pressed={!!isEnd || !!inRange}
              disabled={day > today}
              onClick={() => onPick(day)}
              className={cn(
                "h-8 w-8 rounded-md focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none disabled:text-muted-foreground/40",
                isEnd && "bg-primary font-semibold text-primary-foreground",
                inRange && "rounded-none bg-muted",
                !isEnd && !inRange && "hover:bg-muted",
                isToday && !isEnd && "font-semibold underline underline-offset-4",
              )}
            >
              {i + 1}
            </button>
          );
        })}
      </div>
    </div>
  );
}
