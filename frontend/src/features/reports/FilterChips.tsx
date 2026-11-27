// The report's filters as chips worded as the printed report's, each opening a small editor, and an Add filter menu.
import { ListFilterPlusIcon, XIcon } from "lucide-react";
import { useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useUser } from "@/auth/auth";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { departmentLabel } from "@/features/dashboard/breakdowns";
import { Calendar } from "@/features/dashboard/DateRangePicker";
import { useTenantNames } from "@/features/tenants/api";
import {
  activeChips,
  alwaysShown,
  availableChips,
  CHIP_NAMES,
  CHIP_ORDER,
  chipText,
  clearChip,
  periodFilters,
  SWITCHES,
  type ChipContext,
  type ChipKind,
} from "./chips";
import {
  NO_DEPARTMENT,
  OUTCOME_LABELS,
  RANGE_LABELS,
  type ReportCatalog,
  type ReportFilters,
  type ReportKey,
  type ReportOutcome,
  type ReportRange,
} from "./types";

type Change = (partial: Partial<ReportFilters>) => void;

/** Editors that are one radio group: on open, focus goes to the checked radio, as Tab into a native group does. */
const RADIO_KINDS: ReadonlySet<ChipKind> = new Set(["date", "period_by", "hours", "callers", "returned", "organisation"]);
const MAX_SECONDS = 86_400;

function focusCheckedRadio(event: Event) {
  const radio = (event.currentTarget as HTMLElement | null)?.querySelector<HTMLInputElement>('input[type="radio"]:checked');
  if (!radio) return;
  event.preventDefault();
  radio.focus();
}

export function FilterChips({ reportKey, filters, catalog, onChange }: {
  /** The report the chips are for: Period summary alone has Totals by. */
  reportKey: ReportKey;
  filters: ReportFilters;
  /** Undefined until the catalogue loads (or if it fails): departments and people then have nothing to list. */
  catalog: ReportCatalog | undefined;
  onChange: Change;
}) {
  const user = useUser();
  const tenantNames = useTenantNames();
  const ctx: ChipContext = { departments: catalog?.departments ?? [], tenantNames, operator: user.is_super_admin, reportKey };

  // The chip whose editor is open. A filter picked from the menu shows as a chip while its editor is open, and goes
  // if it closes with nothing set.
  const [open, setOpen] = useState<ChipKind | null>(null);
  // A chip just applied and closed, kept until the new filters arrive (the address updates a moment later), so it
  // doesn't blink out and take focus with it.
  const [held, setHeld] = useState<{ kind: ChipKind; filters: ReportFilters } | null>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  const focusAdd = useRef(false);
  const fromMenu = useRef<ChipKind | null>(null);
  const leftOutside = useRef(false);

  const active = activeChips(filters, ctx);
  const isActive = (kind: ChipKind) => active.some((chip) => chip.kind === kind);
  const shown = CHIP_ORDER.filter(
    (kind) => isActive(kind) || kind === open || (held?.kind === kind && held.filters === filters),
  );
  const available = availableChips(filters, ctx);

  const close = (kind: ChipKind) => {
    setHeld({ kind, filters });
    setOpen(null);
  };
  const remove = (kind: ChipKind) => {
    focusAdd.current = true;
    setHeld(null);
    setOpen(null);
    onChange(clearChip(kind));
  };
  const pick = (kind: ChipKind) => {
    if (kind in SWITCHES) onChange({ [SWITCHES[kind as keyof typeof SWITCHES]]: true });
    else fromMenu.current = kind; // opened once the menu has closed and let go of focus
  };

  return (
    // Never printed: the print view has the server's chips as one line in the header (ReportHeader).
    <div className="flex flex-wrap items-center gap-2 print:hidden">
      <ul aria-label="Filters" className="flex min-w-0 flex-wrap gap-2">
        {shown.map((kind) => (
          <li key={kind} className="max-w-full">
            <Popover
              open={open === kind}
              onOpenChange={(next) => {
                if (next) return setOpen(kind);
                // Its chip goes, so focus can't go back to it; unless the person clicked or tabbed somewhere else.
                if (!isActive(kind) && !leftOutside.current) focusAdd.current = true;
                leftOutside.current = false;
                setOpen(null);
              }}
            >
              <PopoverTrigger asChild>
                <button
                  type="button"
                  className="inline-flex h-7 max-w-full items-center rounded-full border bg-card px-3 text-xs font-medium transition-colors outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 aria-expanded:bg-muted"
                >
                  <span className="truncate">{isActive(kind) ? chipText(kind, filters, ctx) : CHIP_NAMES[kind]}</span>
                </button>
              </PopoverTrigger>
              <PopoverContent
                align="start"
                aria-label={`Change ${CHIP_NAMES[kind].toLowerCase()}`}
                className={
                  kind === "date"
                    ? "w-auto max-w-[calc(100vw-2rem)] max-h-(--radix-popover-content-available-height) overflow-y-auto"
                    : "w-72 max-w-[calc(100vw-2rem)] max-h-(--radix-popover-content-available-height) overflow-y-auto"
                }
                onOpenAutoFocus={RADIO_KINDS.has(kind) ? focusCheckedRadio : undefined}
                onInteractOutside={() => {
                  leftOutside.current = true;
                }}
                onCloseAutoFocus={(event) => {
                  if (!focusAdd.current) return;
                  focusAdd.current = false;
                  event.preventDefault();
                  addRef.current?.focus();
                }}
              >
                <Editor
                  kind={kind}
                  filters={filters}
                  ctx={ctx}
                  catalog={catalog}
                  onChange={onChange}
                  onApply={(partial) => {
                    onChange(partial);
                    close(kind);
                  }}
                />
                {!alwaysShown(kind, ctx) && (
                  <div className={kind in SWITCHES ? undefined : "mt-3 border-t pt-2"}>
                    <Button type="button" variant="ghost" size="sm" className="-ml-2.5" onClick={() => remove(kind)}>
                      <XIcon data-icon="inline-start" aria-hidden="true" />
                      Remove filter
                    </Button>
                  </div>
                )}
              </PopoverContent>
            </Popover>
          </li>
        ))}
      </ul>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button ref={addRef} type="button" variant="ghost" size="sm">
            <ListFilterPlusIcon data-icon="inline-start" aria-hidden="true" />
            Add filter
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          className="w-auto"
          onCloseAutoFocus={(event) => {
            const kind = fromMenu.current;
            if (!kind) return;
            fromMenu.current = null;
            event.preventDefault();
            setOpen(kind);
          }}
        >
          {available.length ? (
            available.map((kind) => (
              <DropdownMenuItem key={kind} onSelect={() => pick(kind)}>
                {CHIP_NAMES[kind]}
              </DropdownMenuItem>
            ))
          ) : (
            <DropdownMenuItem disabled>Every filter is in use</DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

function Editor({ kind, filters, ctx, catalog, onChange, onApply }: {
  kind: ChipKind;
  filters: ReportFilters;
  ctx: ChipContext;
  catalog: ReportCatalog | undefined;
  onChange: Change;
  /** For editors with an Apply or Show button: changes the filters and closes. */
  onApply: Change;
}) {
  switch (kind) {
    case "date":
      return <DateEditor filters={filters} onChange={onChange} onApply={onApply} />;
    case "hours":
      return (
        <Choices
          legend="Hours"
          value={filters.hours}
          options={[["all", "All hours"], ["business", "Business hours only"], ["after", "After hours only"]]}
          onChoose={(hours) => onChange({ hours })}
        />
      );
    case "callers":
      return (
        <Choices
          legend="Callers"
          value={filters.callers}
          options={[["all", "All callers"], ["staff", "Staff only"], ["outside", "Outside callers only"]]}
          onChoose={(callers) => onChange({ callers })}
        />
      );
    case "returned":
      return (
        <Choices
          legend="Messages"
          value={filters.returned}
          options={[["all", "All messages"], ["returned", "Returned"], ["not_returned", "Not returned"]]}
          onChoose={(returned) => onChange({ returned })}
        />
      );
    case "organisation":
      return (
        <Choices
          legend="Organisation"
          value={filters.tenant_id === null ? "all" : String(filters.tenant_id)}
          options={[["all", "All organisations"], ...[...ctx.tenantNames].map(([id, name]): [string, string] => [String(id), name])]}
          onChoose={(id) => onChange(id === "all" ? clearChip("organisation") : { tenant_id: Number(id), departments: [], people: [] })}
        />
      );
    case "departments": {
      const listed = ctx.departments.map((d) => ({ key: d.key, label: d.label }));
      const extra = filters.departments.filter((key) => !listed.some((d) => d.key === key));
      const options = [...listed, ...extra.map((key) => ({ key, label: key === NO_DEPARTMENT ? "No department" : departmentLabel(key) }))];
      return <Checks legend="Departments" options={options} chosen={filters.departments} onChoose={(departments) => onChange({ departments })} />;
    }
    case "people": {
      const listed = catalog?.people ?? [];
      const names = [...listed, ...filters.people.filter((name) => !listed.includes(name))];
      return (
        <Checks
          legend="People put through to"
          options={names.map((name) => ({ key: name, label: name }))}
          chosen={filters.people}
          onChoose={(people) => onChange({ people })}
          empty="No one has been put through yet."
        />
      );
    }
    case "outcomes":
      return (
        <Checks
          legend="Outcomes"
          options={(Object.keys(OUTCOME_LABELS) as ReportOutcome[]).map((key) => ({ key, label: OUTCOME_LABELS[key] }))}
          chosen={filters.outcomes}
          onChoose={(outcomes) => onChange({ outcomes: outcomes as ReportOutcome[] })}
        />
      );
    case "test_calls":
      return <TestCallsEditor filters={filters} onChange={onChange} />;
    case "caller_number":
      return <CallerNumberEditor filters={filters} onApply={onApply} />;
    case "length":
      return <LengthEditor filters={filters} onApply={onApply} />;
    default:
      return null; // the switches: their chip says it all, and holds only Remove filter
  }
}

function Choices<V extends string>({ legend, value, options, onChoose }: {
  legend: string;
  value: V;
  options: [V, string][];
  onChoose: (value: V) => void;
}) {
  const name = useId();
  return (
    <fieldset className="grid gap-0.5">
      <legend className="mb-1.5 text-sm font-medium">{legend}</legend>
      {options.map(([option, label]) => (
        <label key={option} className="flex min-h-8 cursor-pointer items-center gap-2.5 rounded-md px-2 text-sm hover:bg-muted">
          <input
            type="radio"
            name={name}
            value={option}
            checked={value === option}
            onChange={() => onChoose(option)}
            className="size-4 shrink-0 accent-primary"
          />
          {label}
        </label>
      ))}
    </fieldset>
  );
}

function Checks({ legend, options, chosen, onChoose, empty }: {
  legend: string;
  options: { key: string; label: string }[];
  chosen: string[];
  /** The new list: a ticked item goes after the ones already chosen, so the chip keeps their order. */
  onChoose: (next: string[]) => void;
  empty?: string;
}) {
  const id = useId();
  return (
    <fieldset className="grid gap-0.5">
      <legend className="mb-1 text-sm font-medium">{legend}</legend>
      <p className="mb-1.5 text-xs text-muted-foreground">{options.length ? "None ticked means all." : empty}</p>
      <div className="grid max-h-64 gap-0.5 overflow-y-auto">
        {options.map((option, i) => (
          <div key={option.key} className="flex min-h-8 items-center gap-2.5 rounded-md px-2 hover:bg-muted">
            <Checkbox
              id={`${id}-${i}`}
              aria-label={option.label}
              checked={chosen.includes(option.key)}
              onCheckedChange={(on) =>
                onChoose(on === true ? [...chosen, option.key] : chosen.filter((key) => key !== option.key))
              }
            />
            <label htmlFor={`${id}-${i}`} className="min-w-0 flex-1 cursor-pointer py-1.5 text-sm">
              {option.label}
            </label>
          </div>
        ))}
      </div>
    </fieldset>
  );
}

function DateEditor({ filters, onChange, onApply }: { filters: ReportFilters; onChange: Change; onApply: Change }) {
  // "Custom dates" is chosen here until the calendar's Show: half-entered dates stay in the calendar, never the address.
  const [custom, setCustom] = useState(filters.range === "custom");
  const ranges = Object.entries(RANGE_LABELS) as [ReportRange, string][];
  const initial = filters.range === "custom" && filters.date_from && filters.date_to
    ? { from: filters.date_from, to: filters.date_to } : null;
  return (
    <div className="grid gap-4">
      <Choices
        legend="Dates"
        value={custom ? "custom" : filters.range}
        options={ranges}
        onChoose={(range) => {
          setCustom(range === "custom");
          if (range !== "custom") onChange({ range, date_from: null, date_to: null });
        }}
      />
      {custom && (
        <div className="border-t pt-4">
          <Calendar initial={initial} onDone={(period) => onApply(periodFilters(period))} />
        </div>
      )}
    </div>
  );
}

function TestCallsEditor({ filters, onChange }: { filters: ReportFilters; onChange: Change }) {
  const id = useId();
  return (
    <div className="flex items-center gap-2.5">
      <Checkbox id={id} checked={filters.include_test} onCheckedChange={(on) => onChange({ include_test: on === true })} />
      <Label htmlFor={id} className="font-normal">Include test calls</Label>
    </div>
  );
}

function FieldError({ id, children }: { id: string; children: ReactNode }) {
  return <p id={id} className="text-xs text-destructive">{children}</p>;
}

function CallerNumberEditor({ filters, onApply }: { filters: ReportFilters; onApply: Change }) {
  const id = useId();
  const [number, setNumber] = useState(filters.caller_number ?? "");
  const [match, setMatch] = useState(filters.caller_match);
  const [error, setError] = useState<string | null>(null);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const value = number.trim();
    if (!value) return setError("Enter a number, or the start of one.");
    onApply({ caller_number: value, caller_match: match });
  };
  return (
    <form noValidate onSubmit={submit} className="grid gap-3">
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-number`}>Number</Label>
        <Input
          id={`${id}-number`}
          value={number}
          maxLength={64}
          inputMode="tel"
          autoComplete="off"
          aria-invalid={!!error}
          aria-describedby={error ? `${id}-error` : undefined}
          onChange={(e) => {
            setNumber(e.target.value);
            setError(null);
          }}
        />
        {error && <FieldError id={`${id}-error`}>{error}</FieldError>}
      </div>
      <Choices legend="Match" value={match} options={[["exact", "Exact"], ["starts_with", "Starts with"]]} onChoose={setMatch} />
      <Button type="submit" size="sm" className="justify-self-end">Apply</Button>
    </form>
  );
}

/** "" -> null; whole seconds up to a day -> the number; anything else -> undefined (not valid). */
function seconds(text: string): number | null | undefined {
  const value = text.trim();
  if (!value) return null;
  return /^\d{1,5}$/.test(value) && Number(value) <= MAX_SECONDS ? Number(value) : undefined;
}

function LengthEditor({ filters, onApply }: { filters: ReportFilters; onApply: Change }) {
  const id = useId();
  const [shortest, setShortest] = useState(filters.min_seconds === null ? "" : String(filters.min_seconds));
  const [longest, setLongest] = useState(filters.max_seconds === null ? "" : String(filters.max_seconds));
  const [error, setError] = useState<string | null>(null);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const min = seconds(shortest);
    const max = seconds(longest);
    if (min === undefined || max === undefined) return setError(`Enter whole seconds, up to ${MAX_SECONDS.toLocaleString("en-GB")}.`);
    if (min === null && max === null) return setError("Enter a shortest or a longest length.");
    if (min !== null && max !== null && max < min) return setError("The longest can't be shorter than the shortest.");
    onApply({ min_seconds: min, max_seconds: max });
  };
  const field = (key: "min" | "max", label: string, value: string, set: (v: string) => void) => (
    <div className="grid gap-1.5">
      <Label htmlFor={`${id}-${key}`}>{label}</Label>
      <Input
        id={`${id}-${key}`}
        value={value}
        inputMode="numeric"
        autoComplete="off"
        aria-invalid={!!error}
        aria-describedby={error ? `${id}-error` : undefined}
        onChange={(e) => {
          set(e.target.value);
          setError(null);
        }}
        className="tabular-nums"
      />
    </div>
  );
  return (
    <form noValidate onSubmit={submit} className="grid gap-3">
      <div className="grid grid-cols-2 gap-3">
        {field("min", "Shortest (seconds)", shortest, setShortest)}
        {field("max", "Longest (seconds)", longest, setLongest)}
      </div>
      {error && <FieldError id={`${id}-error`}>{error}</FieldError>}
      <Button type="submit" size="sm" className="justify-self-end">Apply</Button>
    </form>
  );
}
