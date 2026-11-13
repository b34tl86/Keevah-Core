// Settings → Platform → AI cost (super admin): every organisation's calls and minutes for a chosen month,
// with an estimate of what the AI cost from the rates set here, a CSV of the same table, and the rates form.
// The estimate is never a bill; rates apply from the month they're saved and never rewrite earlier months.
import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { DownloadIcon } from "lucide-react";
import { useEffect, useId, useMemo, useState, type ComponentProps } from "react";
import { useForm } from "react-hook-form";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { cn } from "cn";
import { InfoTip } from "@/components/common/InfoTip";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { applyFieldErrors } from "@/features/users/form-errors";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { errorMessage, isStatus, type ApiError } from "@/lib/errors";
import type { CostRates, PlatformUsage } from "@/types/api";
import { costRatesQuery, platformUsageQuery, usageApi, usageCsvUrl, usageKeys } from "./api";
import { formatCount, formatMoney, formatMonth, formatRate, parseMonth, recentMonths } from "./format";

/** How far back the month picker goes. */
const PICKER_MONTHS = 24;
const TABLE_HEADING_ID = "usage-by-organisation";
const CURRENCY_FIELD_ID = "rates-currency";

export function PlatformUsagePage() {
  const [params, setParams] = useSearchParams();
  const pickerId = useId();
  const months = useMemo(() => recentMonths(PICKER_MONTHS), []);
  const chosen = parseMonth(params.get("month"));
  // With none chosen, the API picks this month and says which, so the page and the API never disagree about it.
  const usage = useQuery({ ...platformUsageQuery(chosen), placeholderData: keepPreviousData });
  const data = usage.data;
  const month = chosen ?? data?.month ?? null;
  // An older month from a bookmark (or the API's, should this computer's clock be off) still gets a place.
  const options = month === null || months.includes(month) ? months : [...months, month].sort().reverse();

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader
        title="AI cost"
        description="Every organisation's calls and call minutes for a month, with an estimate of what the AI cost."
        info="The estimate comes from the rates below; it isn't a bill. Test calls aren't counted."
        actions={
          <Button variant="outline" asChild>
            <a href={usageCsvUrl(month)} download>
              <DownloadIcon data-icon="inline-start" aria-hidden="true" />
              Download CSV
            </a>
          </Button>
        }
      />

      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="flex items-center gap-1">
          <label htmlFor={pickerId} className="text-sm font-medium">
            Month
          </label>
          <InfoTip label="Month" id={`${pickerId}-help`}>
            Months follow each organisation&apos;s own time zone.
          </InfoTip>
        </div>
        <NativeSelect
          id={pickerId}
          aria-describedby={`${pickerId}-help`}
          value={month ?? ""}
          onChange={(e) => setParams({ month: e.target.value })}
          className="w-48"
        >
          {/* Until the API has said which month this is. */}
          {month === null && <option value="">This month</option>}
          {options.map((m) => (
            <option key={m} value={m}>
              {formatMonth(m)}
            </option>
          ))}
        </NativeSelect>
      </div>

      {usage.isError && !data ? (
        <ErrorState error={usage.error} title="Couldn't load the usage" onRetry={() => void usage.refetch()} />
      ) : !data ? (
        <div className="space-y-3" aria-busy="true">
          <span className="sr-only" role="status">
            Loading the usage…
          </span>
          <Skeleton className="h-6 w-56" aria-hidden="true" />
          <Skeleton className="h-48 w-full" aria-hidden="true" />
        </div>
      ) : (
        <ByOrganisation usage={data} busy={usage.isPlaceholderData} />
      )}

      <RatesSection />
    </div>
  );
}

function ByOrganisation({ usage, busy }: { usage: PlatformUsage; busy: boolean }) {
  const { currency, rate, rows, totals } = usage;
  const cost = (value: number | null) => (value === null ? "—" : formatMoney(value));
  return (
    <section aria-labelledby={TABLE_HEADING_ID} className="space-y-3">
      <div className="space-y-1">
        <h2 id={TABLE_HEADING_ID} className="text-xl font-semibold tracking-[-0.01em]">
          By organisation
        </h2>
        <p className="text-sm text-muted-foreground">
          {rate ? (
            `Estimated at ${currency} ${formatRate(rate.per_minute)} a minute and ${currency} ${formatRate(rate.per_call)} a call, the rates in force in ${formatMonth(usage.month)}.`
          ) : (
            <>
              No rates were in force in {formatMonth(usage.month)}.{" "}
              <a
                href="#rates"
                onClick={() => setTimeout(() => document.getElementById(CURRENCY_FIELD_ID)?.focus(), 0)}
              >
                Set rates to see an estimate
              </a>
              .
            </>
          )}
        </p>
      </div>
      {rows.length === 0 ? (
        <p className="rounded-md border bg-card px-4 py-6 text-sm text-muted-foreground">No organisations yet.</p>
      ) : (
        <div className="overflow-hidden rounded-md border bg-card">
          <Table
            aria-label={`By organisation, ${formatMonth(usage.month)}`}
            aria-busy={busy || undefined}
            className={cn("transition-opacity", busy && "opacity-60")}
          >
            <TableHeader>
              <TableRow>
                <TableHead scope="col">Organisation</TableHead>
                <TableHead scope="col" className="text-right">
                  Calls
                </TableHead>
                <TableHead scope="col" className="text-right">
                  Minutes
                </TableHead>
                <TableHead scope="col" className="text-right">
                  Estimated cost ({currency})
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((row) => (
                <TableRow key={row.tenant_id}>
                  <th scope="row" className="max-w-64 truncate px-3 py-3 text-left font-medium">
                    {/* That organisation's months: from when it joined (or its first calls), at most 12. */}
                    <Link to={`/settings/usage?tenant_id=${row.tenant_id}`}>{row.name}</Link>
                  </th>
                  <TableCell className="text-right">{formatCount(row.calls)}</TableCell>
                  <TableCell className="text-right">{formatCount(row.minutes)}</TableCell>
                  <TableCell className="text-right">{cost(row.estimated_cost)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
            <TableFooter>
              <TableRow className="hover:bg-transparent">
                <th scope="row" className="px-3 py-3 text-left font-semibold">
                  Total
                </th>
                <TableCell className="text-right font-semibold">{formatCount(totals.calls)}</TableCell>
                <TableCell className="text-right font-semibold">{formatCount(totals.minutes)}</TableCell>
                <TableCell className="text-right font-semibold">{cost(totals.estimated_cost)}</TableCell>
              </TableRow>
            </TableFooter>
          </Table>
        </div>
      )}
    </section>
  );
}

// Same limits as backend/services/ai_cost.py: a three-letter code, and amounts from 0 to 100,000.
const AMOUNT = /^\d{1,6}(\.\d{1,6})?$/;
const amount = z
  .string()
  .trim()
  .refine((v) => AMOUNT.test(v) && Number(v) <= 100_000, "Enter an amount from 0 to 100,000, like 0.015.");
const schema = z.object({
  currency: z
    .string()
    .trim()
    .toUpperCase()
    .regex(/^[A-Z]{3}$/, "Use a three-letter currency code, like USD or AED."),
  per_minute: amount,
  per_call: amount,
});
type Values = z.input<typeof schema>;
const FIELDS = ["currency", "per_minute", "per_call"] as const;

/** The form starts from the rates in force now (the latest period); with none yet, empty amounts in USD. */
function toValues(rates: CostRates): Values {
  const now = recentMonths(1)[0]!;
  const current = rates.periods.filter((p) => p.from_month <= now).at(-1);
  return {
    currency: rates.currency,
    per_minute: current ? String(current.per_minute) : "",
    per_call: current ? String(current.per_call) : "",
  };
}

function RatesSection() {
  const rates = useQuery(costRatesQuery());
  return (
    <Section
      id="rates"
      title="AI cost rates"
      info="What the AI costs you, to estimate each organisation's cost: a price per call minute and per call. A change applies from this month on; earlier months keep the rates they had."
    >
      {rates.isError ? (
        <ErrorState error={rates.error} title="Couldn't load the rates" onRetry={() => void rates.refetch()} />
      ) : rates.isPending ? (
        <Skeleton className="h-32 w-full" aria-hidden="true" />
      ) : (
        <RatesForm saved={rates.data} />
      )}
    </Section>
  );
}

function RatesForm({ saved }: { saved: CostRates }) {
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values, unknown, z.output<typeof schema>>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: toValues(saved),
  });
  const { errors, isDirty } = form.formState;
  useUnsavedChangesGuard(isDirty);
  useEffect(() => form.reset(toValues(saved)), [form, saved]);

  const save = useMutation({
    mutationFn: usageApi.saveRates,
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      queryClient.setQueryData(usageKeys.rates, updated);
      // The month's estimate may have changed with them.
      void queryClient.invalidateQueries({ queryKey: ["usage", "platform"] });
      const from = updated.periods.at(-1)?.from_month;
      toast.success(
        from
          ? `AI cost rates saved. They apply from ${formatMonth(from)}; earlier months keep theirs.`
          : "AI cost rates saved.",
      );
    },
    onError: (error) => {
      setFormError(isStatus(error, 422) ? applyFieldErrors(form, (error as ApiError).fieldErrors, FIELDS) : errorMessage(error));
    },
  });

  const onSubmit = form.handleSubmit((v) => {
    setFormError(null);
    save.mutate({ currency: v.currency, per_minute: Number(v.per_minute), per_call: Number(v.per_call) });
  });

  const field = (
    name: (typeof FIELDS)[number],
    label: string,
    help: string,
    props: ComponentProps<"input">,
    more?: string,
  ) => {
    const id = name === "currency" ? CURRENCY_FIELD_ID : `rates-${name}`;
    return (
      <Field data-invalid={!!errors[name]}>
        {more ? (
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor={id}>{label}</FieldLabel>
            <InfoTip label={label} id={`${id}-more`}>
              {more}
            </InfoTip>
          </div>
        ) : (
          // As tall as the label beside it with a "?", so the three boxes line up.
          <FieldLabel htmlFor={id} className="min-h-6">
            {label}
          </FieldLabel>
        )}
        <Input
          id={id}
          autoComplete="off"
          spellCheck={false}
          aria-invalid={!!errors[name]}
          aria-describedby={`${id}-help${more ? ` ${id}-more` : ""}${errors[name] ? ` ${id}-error` : ""}`}
          {...props}
          {...form.register(name)}
        />
        <FieldDescription id={`${id}-help`}>{help}</FieldDescription>
        <FieldError id={`${id}-error`}>{errors[name]?.message}</FieldError>
      </Field>
    );
  };

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-5">
      <FormError message={formError} />
      <div className="grid gap-5 sm:grid-cols-[8rem_minmax(0,1fr)_minmax(0,1fr)]">
        {field(
          "currency",
          "Currency",
          "Three letters, like USD.",
          { maxLength: 3, className: "uppercase" },
          "There's one currency for every month: changing it relabels earlier months' estimates, without converting them.",
        )}
        {field("per_minute", "Per minute", "For each call minute (calls are rounded up to whole minutes).", {
          inputMode: "decimal",
          className: "tabular-nums",
        })}
        {field("per_call", "Per call", "For each call, on top of its minutes. 0 for none.", {
          inputMode: "decimal",
          className: "tabular-nums",
        })}
      </div>
      <div className="flex gap-2">
        <Button type="submit" disabled={!isDirty || save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {save.isPending ? "Saving…" : "Save rates"}
        </Button>
        <Button type="button" variant="outline" disabled={!isDirty || save.isPending} onClick={() => form.reset(toValues(saved))}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
