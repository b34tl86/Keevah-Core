import { useQuery } from "@tanstack/react-query";
import { ChevronDownIcon, SearchIcon, SlidersHorizontalIcon } from "lucide-react";
import { useEffect, useEffectEvent, useMemo, useRef, useState, type ComponentProps } from "react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { tenantsQuery } from "@/features/tenants/api";
import { DISPOSITION_ORDER, DISPOSITIONS } from "@/lib/status";
import type { CallLogFilters, Disposition } from "@/types/api";
import { LANGUAGES, languageName } from "./language";
import { FILTER_LABELS, TEXT_FILTER_MAX, isIsoDate, type TextFilterKey, type UpdateOptions } from "./useCallLogFilters";

export const FILTER_DEBOUNCE_MS = 300;
// Radix Select can't use "" as an item value.
const ANY = "all";
const TYPING: UpdateOptions = { replace: true };

const MORE_TEXT_FIELDS: Array<{ key: TextFilterKey; placeholder?: string; inputMode?: "tel" }> = [
  { key: "caller_id", inputMode: "tel" },
  { key: "caller_name" },
  { key: "caller_company" },
  { key: "reference_number", placeholder: "Invoice or ticket no." },
];

export function FilterBar({
  filters,
  canFilterTenant,
  onChange,
}: {
  filters: CallLogFilters;
  canFilterTenant: boolean;
  onChange: (partial: Partial<CallLogFilters>, options?: UpdateOptions) => void;
}) {
  const moreActive = MORE_TEXT_FIELDS.some(({ key }) => filters[key]) || filters.tenant_id !== undefined || filters.language !== undefined;
  const [moreOpen, setMoreOpen] = useState(moreActive);

  return (
    <Card>
      <CardContent>
        <form role="search" aria-label="Filter calls" className="space-y-3" onSubmit={(e) => e.preventDefault()}>
          <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-12">
            <Field className="sm:col-span-3 lg:col-span-5">
              <FieldLabel htmlFor="call-filter-q">Search calls</FieldLabel>
              <div className="relative">
                <SearchIcon
                  aria-hidden="true"
                  className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
                />
                <DebouncedInput
                  id="call-filter-q"
                  type="search"
                  className="pl-8"
                  placeholder="Caller, company, reference or intent"
                  maxLength={TEXT_FILTER_MAX.q}
                  autoComplete="off"
                  value={filters.q ?? ""}
                  onCommit={(q) => onChange({ q }, TYPING)}
                />
              </div>
            </Field>

            <OutcomeField className="lg:col-span-3" filters={filters} onChange={onChange} />

            <DateRangeFields
              className="sm:col-span-2 lg:col-span-4"
              from={filters.date_from ?? ""}
              to={filters.date_to ?? ""}
              onCommit={(range) => onChange(range, TYPING)}
            />
          </div>

          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="-ml-2"
            aria-expanded={moreOpen}
            aria-controls="call-filter-more"
            onClick={() => setMoreOpen((open) => !open)}
          >
            <SlidersHorizontalIcon data-icon="inline-start" aria-hidden="true" />
            More filters
            <ChevronDownIcon
              data-icon="inline-end"
              aria-hidden="true"
              className={cn("transition-transform", moreOpen && "rotate-180")}
            />
          </Button>

          {/* Kept mounted while closed so half-typed values survive collapsing the panel. It folds open by its row
              height (as Settings' groups do); closed, it's out of the tab order and hidden from screen readers. The
              clip box reaches 4px past each side so the fields' focus rings aren't cut off. */}
          <div
            id="call-filter-more"
            inert={!moreOpen}
            aria-hidden={!moreOpen || undefined}
            className={cn(
              "grid transition-[grid-template-rows] duration-200 ease-out motion-reduce:transition-none",
              moreOpen ? "grid-rows-[1fr]" : "grid-rows-[0fr]",
            )}
          >
          <div className={cn("-mx-1 overflow-hidden px-1 transition-opacity duration-200", !moreOpen && "opacity-0")}>
          <div className={cn("grid gap-4 pt-1 pb-1 sm:grid-cols-2", canFilterTenant ? "lg:grid-cols-6" : "lg:grid-cols-5")}>
            <MoreFields filters={filters} canFilterTenant={canFilterTenant} onChange={onChange} />
          </div>
          </div>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

type ChangeHandler = (partial: Partial<CallLogFilters>, options?: UpdateOptions) => void;

function OutcomeField({ filters, onChange, className }: { filters: CallLogFilters; onChange: ChangeHandler; className?: string }) {
  return (
    <Field className={className}>
      <FieldLabel htmlFor="call-filter-outcome">{FILTER_LABELS.disposition}</FieldLabel>
      <Select
        value={filters.disposition ?? ANY}
        onValueChange={(value) => onChange({ disposition: value === ANY ? undefined : (value as Disposition) })}
      >
        <SelectTrigger id="call-filter-outcome" className="w-full">
          <SelectValue placeholder="Any outcome" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ANY}>Any outcome</SelectItem>
          {DISPOSITION_ORDER.map((d) => (
            <SelectItem key={d} value={d}>
              {DISPOSITIONS[d].label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </Field>
  );
}

/** The text, language, organisation and yes-or-no filters that sit under "More filters". */
function MoreFields({ filters, canFilterTenant, onChange }: { filters: CallLogFilters; canFilterTenant: boolean; onChange: ChangeHandler }) {
  return (
    <>
      {MORE_TEXT_FIELDS.map(({ key, placeholder, inputMode }) => (
        <Field key={key}>
          <FieldLabel htmlFor={`call-filter-${key}`}>{FILTER_LABELS[key]}</FieldLabel>
          <DebouncedInput
            id={`call-filter-${key}`}
            placeholder={placeholder}
            inputMode={inputMode}
            maxLength={TEXT_FILTER_MAX[key]}
            autoComplete="off"
            value={filters[key] ?? ""}
            onCommit={(value) => onChange({ [key]: value }, TYPING)}
          />
        </Field>
      ))}
      <Field>
        <FieldLabel htmlFor="call-filter-language">{FILTER_LABELS.language}</FieldLabel>
        <Select
          value={filters.language ?? ANY}
          onValueChange={(value) => onChange({ language: value === ANY ? undefined : value })}
        >
          <SelectTrigger id="call-filter-language" className="w-full">
            <SelectValue placeholder="Any language" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ANY}>Any language</SelectItem>
            {LANGUAGES.map((l) => (
              <SelectItem key={l.code} value={l.code}>
                {l.name}
              </SelectItem>
            ))}
            {filters.language && !LANGUAGES.some((l) => l.code === filters.language) && (
              <SelectItem value={filters.language}>{languageName(filters.language)}</SelectItem>
            )}
          </SelectContent>
        </Select>
      </Field>
      {canFilterTenant && (
        <OrganisationSelect value={filters.tenant_id} onChange={(tenant_id) => onChange({ tenant_id })} />
      )}
      <Field orientation="horizontal" className="items-start gap-3 sm:col-span-2 lg:col-span-full">
        <Checkbox
          id="call-filter-flagged"
          className="mt-0.5"
          checked={filters.flagged === true}
          aria-describedby="call-filter-flagged-description"
          onCheckedChange={(checked) => onChange({ flagged: checked === true ? true : undefined })}
        />
        <div className="grid gap-1">
          <FieldLabel htmlFor="call-filter-flagged" className="cursor-pointer">
            Only calls where the caller asked for the receptionist's instructions
          </FieldLabel>
          <FieldDescription id="call-filter-flagged-description">
            Someone tried to get it to read out its prompt or settings, or to ignore its rules.
          </FieldDescription>
        </div>
      </Field>
      <Field orientation="horizontal" className="items-start gap-3 sm:col-span-2 lg:col-span-full">
        <Checkbox
          id="call-filter-return-calls"
          className="mt-0.5"
          checked={filters.return_calls === true}
          aria-describedby="call-filter-return-calls-description"
          onCheckedChange={(checked) => onChange({ return_calls: checked === true ? true : undefined })}
        />
        <div className="grid gap-1">
          <FieldLabel htmlFor="call-filter-return-calls" className="cursor-pointer">
            Return calls
          </FieldLabel>
          <FieldDescription id="call-filter-return-calls-description">
            Only callers who were returning a colleague&apos;s missed call.
          </FieldDescription>
        </div>
      </Field>
      <Field orientation="horizontal" className="items-start gap-3 sm:col-span-2 lg:col-span-full">
        <Checkbox
          id="call-filter-meetings"
          className="mt-0.5"
          checked={filters.meetings === true}
          aria-describedby="call-filter-meetings-description"
          onCheckedChange={(checked) => onChange({ meetings: checked === true ? true : undefined })}
        />
        <div className="grid gap-1">
          <FieldLabel htmlFor="call-filter-meetings" className="cursor-pointer">
            Meetings
          </FieldLabel>
          <FieldDescription id="call-filter-meetings-description">Only calls that became a meeting.</FieldDescription>
        </div>
      </Field>
      <Field orientation="horizontal" className="items-start gap-3 sm:col-span-2 lg:col-span-full">
        <Checkbox
          id="call-filter-needs-attention"
          className="mt-0.5"
          checked={filters.needs_attention === true}
          aria-describedby="call-filter-needs-attention-description"
          onCheckedChange={(checked) => onChange({ needs_attention: checked === true ? true : undefined })}
        />
        <div className="grid gap-1">
          <FieldLabel htmlFor="call-filter-needs-attention" className="cursor-pointer">
            Only calls that needed attention
          </FieldLabel>
          <FieldDescription id="call-filter-needs-attention-description">
            The caller seemed frustrated or stuck: they asked for a person, repeated themselves, or were unhappy.
          </FieldDescription>
        </div>
      </Field>
      <Field orientation="horizontal" className="items-start gap-3 sm:col-span-2 lg:col-span-full">
        <Checkbox
          id="call-filter-spam"
          className="mt-0.5"
          checked={filters.spam === true}
          aria-describedby="call-filter-spam-description"
          onCheckedChange={(checked) => onChange({ spam: checked === true ? true : undefined })}
        />
        <div className="grid gap-1">
          <FieldLabel htmlFor="call-filter-spam" className="cursor-pointer">
            Only calls that look like spam
          </FieldLabel>
          <FieldDescription id="call-filter-spam-description">
            The caller said nothing, or the same number kept making very short calls or rang many times.
          </FieldDescription>
        </div>
      </Field>
    </>
  );
}

/** Every filter but the search box, open, for the Filter sheet on phones. */
export function FilterFields({ filters, canFilterTenant, onChange }: { filters: CallLogFilters; canFilterTenant: boolean; onChange: ChangeHandler }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 [&_input:not([type=checkbox])]:h-11 [&_[role=combobox]]:h-11">
      <OutcomeField className="sm:col-span-2" filters={filters} onChange={onChange} />
      <DateRangeFields className="sm:col-span-2" from={filters.date_from ?? ""} to={filters.date_to ?? ""} onCommit={(range) => onChange(range, TYPING)} />
      <MoreFields filters={filters} canFilterTenant={canFilterTenant} onChange={onChange} />
    </div>
  );
}

/**
 * A text input that writes to the URL once typing pauses, and follows the URL when the filter
 * changes elsewhere (a removed chip, Clear all, back/forward) without clobbering what's being typed.
 */
export function DebouncedInput({
  value,
  onCommit,
  ...props
}: Omit<ComponentProps<typeof Input>, "value" | "defaultValue" | "onChange"> & {
  value: string;
  onCommit: (value: string) => void;
}) {
  const [text, setText] = useState(value);
  const debounced = useDebouncedValue(text, FILTER_DEBOUNCE_MS);
  // The last value this input and the URL agreed on; tells our own writes apart from outside ones.
  const synced = useRef(value);
  const commit = useEffectEvent(onCommit);

  useEffect(() => {
    const next = debounced.trim();
    if (next === synced.current) return;
    synced.current = next;
    commit(next);
  }, [debounced]);

  useEffect(() => {
    if (value === synced.current) return;
    synced.current = value;
    setText(value);
  }, [value]);

  return <Input {...props} value={text} onChange={(e) => setText(e.target.value)} />;
}

interface DateRange {
  from: string;
  to: string;
}
const isInverted = (r: DateRange) => Boolean(r.from && r.to && r.from > r.to);
const isApplicable = (r: DateRange) => (!r.from || isIsoDate(r.from)) && (!r.to || isIsoDate(r.to)) && !isInverted(r);
const sameRange = (a: DateRange, b: DateRange) => a.from === b.from && a.to === b.to;

/** From / To dates. An inverted range shows an inline error and isn't applied. */
function DateRangeFields({
  from,
  to,
  onCommit,
  className,
}: {
  from: string;
  to: string;
  onCommit: (range: Pick<CallLogFilters, "date_from" | "date_to">) => void;
  className?: string;
}) {
  const [range, setRange] = useState<DateRange>({ from, to });
  // Typing a year into a date input fires a change per digit; wait for it to settle.
  const debounced = useDebouncedValue(range, FILTER_DEBOUNCE_MS);
  const synced = useRef<DateRange>({ from, to });
  const commit = useEffectEvent(onCommit);
  const inverted = isInverted(range);

  useEffect(() => {
    if (!isApplicable(debounced) || sameRange(debounced, synced.current)) return;
    synced.current = debounced;
    commit({ date_from: debounced.from || undefined, date_to: debounced.to || undefined });
  }, [debounced]);

  useEffect(() => {
    const next = { from, to };
    if (sameRange(next, synced.current)) return;
    synced.current = next;
    setRange(next);
  }, [from, to]);

  const errorId = "call-filter-dates-error";
  const invalidProps = inverted ? { "aria-invalid": true, "aria-describedby": errorId } : {};
  return (
    <div className={cn("grid grid-cols-2 gap-x-3 gap-y-2", className)}>
      <Field data-invalid={inverted || undefined}>
        <FieldLabel htmlFor="call-filter-from">{FILTER_LABELS.date_from}</FieldLabel>
        <Input
          id="call-filter-from"
          type="date"
          max={range.to || undefined}
          value={range.from}
          onChange={(e) => setRange((r) => ({ ...r, from: e.target.value }))}
          {...invalidProps}
        />
      </Field>
      <Field data-invalid={inverted || undefined}>
        <FieldLabel htmlFor="call-filter-to">{FILTER_LABELS.date_to}</FieldLabel>
        <Input
          id="call-filter-to"
          type="date"
          min={range.from || undefined}
          value={range.to}
          onChange={(e) => setRange((r) => ({ ...r, to: e.target.value }))}
          {...invalidProps}
        />
      </Field>
      {inverted && (
        <FieldError id={errorId} className="col-span-2">
          “From” must be on or before “To”. The dates aren’t applied until then.
        </FieldError>
      )}
    </div>
  );
}

function OrganisationSelect({ value, onChange }: { value?: number; onChange: (tenantId: number | undefined) => void }) {
  // Same query (and cache) as useTenantNames, which feeds the Organisation column.
  const tenants = useQuery({ ...tenantsQuery(), staleTime: 5 * 60_000 });
  const options = useMemo(
    () => [...(tenants.data ?? [])].sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" })),
    [tenants.data],
  );
  const unknownSelected = value !== undefined && tenants.isSuccess && !options.some((t) => t.id === value);

  return (
    <Field>
      <FieldLabel htmlFor="call-filter-tenant">{FILTER_LABELS.tenant_id}</FieldLabel>
      <Select
        value={value === undefined ? ANY : String(value)}
        onValueChange={(v) => onChange(v === ANY ? undefined : Number(v))}
      >
        <SelectTrigger id="call-filter-tenant" className="w-full">
          <SelectValue placeholder={tenants.isPending ? "Loading organisations…" : "All organisations"} />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ANY}>All organisations</SelectItem>
          {options.map((t) => (
            <SelectItem key={t.id} value={String(t.id)}>
              {t.is_active ? t.name : `${t.name} (inactive)`}
            </SelectItem>
          ))}
          {unknownSelected && <SelectItem value={String(value)}>Organisation #{value}</SelectItem>}
        </SelectContent>
      </Select>
      {tenants.isError && (
        <p className="text-xs text-muted-foreground">Couldn’t load the organisation list.</p>
      )}
    </Field>
  );
}
