// Settings → Appointments: the calendars Keevah books into, the kinds of appointment callers can book, when they
// can be booked, and the switch that lets the receptionist book on calls. Owners and admins (appointments.manage);
// a super admin picks the organisation with ?tenant_id=.
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PlusIcon, Trash2Icon, XIcon } from "lucide-react";
import { useEffect, useId, useState, type ComponentProps, type ReactNode } from "react";
import { useFieldArray, useForm, useWatch, type Path, type UseFormReturn } from "react-hook-form";
import { Navigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { z } from "zod";
import { useUser } from "@/auth/auth";
import { PageHeader } from "@/components/common/PageHeader";
import { Section } from "@/components/common/Section";
import { ErrorState, FormError } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { tenantsQuery } from "@/features/tenants/api";
import { applyFieldErrors } from "@/features/users/form-errors";
import { useUnsavedChangesGuard } from "@/hooks/use-unsaved-changes";
import { ApiError, errorMessage, isStatus } from "@/lib/errors";
import { parseTenantId } from "@/lib/params";
import {
  appointmentApi,
  appointmentKeys,
  appointmentSettingsQuery,
  calendarsQuery,
  ownerLine,
  type AppointmentSettings,
  type AppointmentSettingsUpdate,
  type Calendar,
  type Weekday,
} from "./api";
import { CalendarsSection } from "./CalendarsSection";
import { PAGE_COLUMN } from "@/components/common/layout";
import { InfoTip } from "@/components/common/InfoTip";

const PATH = "/settings/appointments";
const MAX_TYPES = 20;
const MAX_PERIODS = 3;
const NAME_MAX = 80;
const CLOCK = /^([01]\d|2[0-3]):[0-5]\d$/;
/**
 * Two columns once the page is wide enough: what callers book and where on the left, when on the right. The right
 * column never goes below the width a day of bookable hours needs on one line.
 */
const COLUMNS = "grid items-start gap-6 @min-[52rem]/appointments:grid-cols-[minmax(0,1fr)_minmax(28rem,1fr)]";

const WEEKDAYS: ReadonlyArray<readonly [Weekday, string]> = [
  ["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"], ["thu", "Thursday"],
  ["fri", "Friday"], ["sat", "Saturday"], ["sun", "Sunday"],
];

/** Minimum notice choices, in minutes. A saved value not in the list is offered too. */
const NOTICE_CHOICES: Array<[number, string]> = [
  [0, "None"],
  [30, "30 minutes"],
  [60, "1 hour"],
  [120, "2 hours"],
  [240, "4 hours"],
  [1440, "1 day"],
  [2880, "2 days"],
];

const whole = (min: number, max: number, message: string) =>
  z.string().trim().refine((v) => /^\d{1,4}$/.test(v) && Number(v) >= min && Number(v) <= max, message);

const period = z.object({ from: z.string(), to: z.string() });
const dayPeriods = z.array(period);

const schema = z.object({
  enabled: z.boolean(),
  hours: z
    .object({ mon: dayPeriods, tue: dayPeriods, wed: dayPeriods, thu: dayPeriods, fri: dayPeriods, sat: dayPeriods, sun: dayPeriods })
    .superRefine((hours, ctx) => {
      for (const [day, label] of WEEKDAYS) {
        const periods = hours[day];
        periods.forEach((p, i) => {
          if (!CLOCK.test(p.from) || !CLOCK.test(p.to)) {
            ctx.addIssue({ code: "custom", path: [day, i, "to"], message: `Enter ${label}'s times as HH:MM.` });
          } else if (p.from >= p.to) {
            ctx.addIssue({ code: "custom", path: [day, i, "to"], message: `On ${label}, each period must start before it ends.` });
          } else if (periods.some((o, j) => j < i && CLOCK.test(o.from) && CLOCK.test(o.to) && p.from < o.to && o.from < p.to)) {
            ctx.addIssue({ code: "custom", path: [day, i, "to"], message: `${label}'s periods overlap.` });
          }
        });
      }
    }),
  days_ahead: whole(1, 365, "Enter a number of days from 1 to 365."),
  min_notice_minutes: z.string(),
  slot_step_minutes: z.enum(["15", "30", "60"]),
  types: z
    .array(
      z.object({
        id: z.string().nullable(),
        name: z.string().trim().min(1, "Enter a name.").max(NAME_MAX, `Up to ${NAME_MAX} characters.`),
        minutes: whole(5, 480, "From 5 to 480 minutes."),
        buffer_before: whole(0, 240, "From 0 to 240 minutes."),
        buffer_after: whole(0, 240, "From 0 to 240 minutes."),
        calendar_id: z.string(),
      }),
    )
    .max(MAX_TYPES, `Up to ${MAX_TYPES} appointment types.`)
    .superRefine((types, ctx) => {
      const seen = new Set<string>();
      types.forEach((t, i) => {
        const key = t.name.trim().toLowerCase();
        if (key && seen.has(key)) ctx.addIssue({ code: "custom", path: [i, "name"], message: "Another type has this name." });
        seen.add(key);
      });
    }),
});
type Values = z.infer<typeof schema>;
type TypeRow = Values["types"][number];

const emptyHours = (): Values["hours"] => ({ mon: [], tue: [], wed: [], thu: [], fri: [], sat: [], sun: [] });

function toValues(s: AppointmentSettings): Values {
  const hours = emptyHours();
  for (const [day] of WEEKDAYS) hours[day] = (s.hours[day] ?? []).map(([from, to]) => ({ from, to }));
  return {
    enabled: s.enabled,
    hours,
    days_ahead: String(s.days_ahead),
    min_notice_minutes: String(s.min_notice_minutes),
    slot_step_minutes: String(s.slot_step_minutes) as Values["slot_step_minutes"],
    types: s.types.map((t) => ({
      id: t.id,
      name: t.name,
      minutes: String(t.minutes),
      buffer_before: String(t.buffer_before),
      buffer_after: String(t.buffer_after),
      calendar_id: t.calendar_id === null ? "" : String(t.calendar_id),
    })),
  };
}

function toBody(v: Values): AppointmentSettingsUpdate {
  return {
    enabled: v.enabled,
    hours: Object.fromEntries(WEEKDAYS.map(([day]) => [day, v.hours[day].map((p) => [p.from, p.to] as [string, string])])),
    days_ahead: Number(v.days_ahead),
    min_notice_minutes: Number(v.min_notice_minutes),
    slot_step_minutes: Number(v.slot_step_minutes) as 15 | 30 | 60,
    types: v.types.map((t) => ({
      id: t.id,
      name: t.name.trim(),
      minutes: Number(t.minutes),
      buffer_before: Number(t.buffer_before),
      buffer_after: Number(t.buffer_after),
      calendar_id: t.calendar_id ? Number(t.calendar_id) : null,
    })),
  };
}

const newType = (calendars: Calendar[]): TypeRow => ({
  id: null,
  name: "",
  minutes: "30",
  buffer_before: "0",
  buffer_after: "0",
  calendar_id: calendars.length === 1 ? String(calendars[0]!.id) : "",
});

export function AppointmentsSettingsPage() {
  const user = useUser();
  const [params] = useSearchParams();
  const isSuper = user.is_super_admin;
  const tenantId = isSuper ? parseTenantId(params.get("tenant_id")) : (user.active?.tenant_id ?? null);
  // A super admin who hasn't chosen yet starts on the first organisation, as the other organisation pages do.
  const choosing = isSuper && tenantId === null && !params.has("tenant_id");
  const tenants = useQuery({ ...tenantsQuery(), enabled: choosing });

  if (isSuper && tenantId === null) {
    if (!choosing) return <Navigate to="/settings/organisations" replace />;
    if (tenants.data) {
      const first = tenants.data[0];
      return <Navigate to={first ? `${PATH}?tenant_id=${first.id}` : "/settings/organisations"} replace />;
    }
    if (tenants.isError) {
      return <ErrorState error={tenants.error} title="Couldn't load organisations" onRetry={() => void tenants.refetch()} />;
    }
    return null;
  }
  if (tenantId === null) {
    return (
      <ErrorState
        title="Organisation not found"
        error={new Error("Your account isn't linked to an organisation.")}
        className="min-h-[50vh]"
      />
    );
  }
  return <Appointments key={tenantId} tenantId={tenantId} />;
}

function Appointments({ tenantId }: { tenantId: number }) {
  const calendars = useQuery(calendarsQuery(tenantId));
  const settings = useQuery(appointmentSettingsQuery(tenantId));
  const failed = calendars.isError ? calendars : settings.isError ? settings : null;

  return (
    <div className={`${PAGE_COLUMN} @container/appointments space-y-6`}>
      <PageHeader
        title="Appointments"
        description="Let callers book, move and cancel appointments on a call. Keevah checks the calendar for free time and adds the booking to it."
      />
      {failed ? (
        <ErrorState
          error={failed.error}
          title={isStatus(failed.error, 404) ? "Organisation not found" : "Couldn't load the appointment settings"}
          onRetry={() => {
            void calendars.refetch();
            void settings.refetch();
          }}
        />
      ) : !calendars.data || !settings.data ? (
        <div aria-busy="true" className="space-y-6">
          <p role="status" className="sr-only">
            Loading appointment settings…
          </p>
          <Skeleton className="h-24" aria-hidden="true" />
          <div className={COLUMNS}>
            <Skeleton className="h-96" aria-hidden="true" />
            <Skeleton className="h-80" aria-hidden="true" />
          </div>
        </div>
      ) : (
        <SettingsForm
          tenantId={tenantId}
          saved={settings.data}
          calendars={calendars.data.calendars}
          calendarsSection={<CalendarsSection tenantId={tenantId} data={calendars.data} />}
        />
      )}
    </div>
  );
}

function SettingsForm({
  tenantId,
  saved,
  calendars,
  calendarsSection,
}: {
  tenantId: number;
  saved: AppointmentSettings;
  calendars: Calendar[];
  calendarsSection: ReactNode;
}) {
  const queryClient = useQueryClient();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: toValues(saved) });
  const { isDirty } = form.formState;
  useUnsavedChangesGuard(isDirty);
  useEffect(() => form.reset(toValues(saved)), [form, saved]);
  const enabled = useWatch({ control: form.control, name: "enabled" });

  const save = useMutation({
    mutationFn: (v: Values) => appointmentApi.saveSettings(tenantId, toBody(v)),
    meta: { handlesErrors: true },
    onSuccess: (updated) => {
      queryClient.setQueryData(appointmentKeys.settings(tenantId), updated);
      form.reset(toValues(updated));
      toast.success("Appointment settings saved");
    },
    onError: (error) => {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) {
        const fields: Array<Path<Values>> = ["days_ahead", "min_notice_minutes", "slot_step_minutes"];
        form.getValues("types").forEach((_t, i) => {
          for (const key of ["name", "minutes", "buffer_before", "buffer_after", "calendar_id"] as const) {
            fields.push(`types.${i}.${key}`);
          }
        });
        setFormError(applyFieldErrors(form, error.fieldErrors, fields));
        return;
      }
      setFormError(errorMessage(error));
    },
  });

  const onSubmit = form.handleSubmit((v) => {
    setFormError(null);
    save.mutate(v);
  });

  // One form round the lot, so Enter saves from any field. The calendars' own buttons aren't part of it.
  return (
    <form onSubmit={(e) => void onSubmit(e)} noValidate aria-label="Appointments" className="space-y-6">
      <Section id="booking" title="Booking on calls">
        <div className="space-y-3">
          <Field orientation="horizontal" className="items-start gap-3">
            <Checkbox
              id="appointments-enabled"
              className="mt-0.5"
              checked={enabled}
              aria-describedby="appointments-enabled-description"
              onCheckedChange={(checked) => form.setValue("enabled", checked === true, { shouldDirty: true })}
            />
            <div className="flex items-center gap-1">
              <FieldLabel htmlFor="appointments-enabled" className="cursor-pointer">
                Let Keevah book appointments on calls
              </FieldLabel>
              <InfoTip label="Let Keevah book appointments on calls" id="appointments-enabled-description">
                Callers can book, move or cancel an appointment. Keevah only offers times that are free in the calendar.
              </InfoTip>
            </div>
          </Field>
          {!saved.ready && (
            <p role="note" className="rounded-lg border border-tone-warning-border bg-tone-warning-bg px-3 py-2 text-sm text-tone-warning-fg">
              {saved.enabled ? "Keevah can't book yet. " : "Booking stays off until it's ready. "}
              {saved.why_not ?? "Connect a calendar and add an appointment type that books into it."}
            </p>
          )}
        </div>
      </Section>

      <div className={COLUMNS}>
        <div className="min-w-0 space-y-6">
          {calendarsSection}
          <TypesSection form={form} calendars={calendars} />
        </div>
        <div className="min-w-0 space-y-6">
          <HoursSection form={form} timeZone={saved.time_zone} />
          <RulesSection form={form} />
        </div>
      </div>

      <FormError message={formError} />
      <div className="flex gap-2">
        <Button type="submit" disabled={!isDirty || save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" aria-hidden="true" />}
          {save.isPending ? "Saving…" : "Save"}
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={!isDirty || save.isPending}
          onClick={() => {
            setFormError(null);
            form.reset(toValues(saved));
          }}
        >
          Cancel
        </Button>
      </div>
    </form>
  );
}

function TypesSection({ form, calendars }: { form: UseFormReturn<Values>; calendars: Calendar[] }) {
  const { control, register } = form;
  const { errors } = form.formState;
  const { fields, append, remove } = useFieldArray({ control, name: "types" });
  const atLimit = fields.length >= MAX_TYPES;
  const listError = errors.types?.message ?? errors.types?.root?.message;

  return (
    <Section
      id="appointment-types"
      title="Appointment types"
      info="What callers can book, how long it takes, and which calendar it goes into. Buffers keep time free before and after."
    >
      <div className="space-y-4">
        {fields.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No appointment types yet. Add one, such as &ldquo;Consultation, 30 minutes&rdquo;.
          </p>
        ) : (
          <ul aria-label="Appointment types" className="space-y-3">
            {fields.map((field, index) => {
              const e = errors.types?.[index];
              const id = `type-${field.id}`;
              const name = form.getValues(`types.${index}.name`)?.trim() || `type ${index + 1}`;
              const describe = (key: keyof TypeRow) => (e?.[key] ? `${id}-${key}-error` : undefined);
              return (
                <li key={field.id} className="@container/type rounded-lg border p-3">
                  {/* Name, then the three lengths side by side, then the calendar with Remove beside it. */}
                  <div className="grid gap-3 @min-[18.5rem]/type:grid-cols-3">
                    <Field data-invalid={!!e?.name} className="@min-[18.5rem]/type:col-span-3">
                      <FieldLabel htmlFor={`${id}-name`}>Name</FieldLabel>
                      <Input
                        id={`${id}-name`}
                        dir="auto"
                        autoComplete="off"
                        aria-invalid={!!e?.name}
                        aria-describedby={describe("name")}
                        {...register(`types.${index}.name`)}
                      />
                      <FieldError id={`${id}-name-error`}>{e?.name?.message}</FieldError>
                    </Field>
                    <Field data-invalid={!!e?.minutes}>
                      <FieldLabel htmlFor={`${id}-minutes`}>
                        Length<span className="sr-only"> (minutes)</span>
                      </FieldLabel>
                      <MinutesInput
                        id={`${id}-minutes`}
                        aria-invalid={!!e?.minutes}
                        aria-describedby={describe("minutes")}
                        {...register(`types.${index}.minutes`)}
                      />
                      <FieldError id={`${id}-minutes-error`}>{e?.minutes?.message}</FieldError>
                    </Field>
                    <Field data-invalid={!!e?.buffer_before}>
                      <FieldLabel htmlFor={`${id}-before`}>
                        Buffer before<span className="sr-only"> (minutes)</span>
                      </FieldLabel>
                      <MinutesInput
                        id={`${id}-before`}
                        aria-invalid={!!e?.buffer_before}
                        aria-describedby={describe("buffer_before")}
                        {...register(`types.${index}.buffer_before`)}
                      />
                      <FieldError id={`${id}-buffer_before-error`}>{e?.buffer_before?.message}</FieldError>
                    </Field>
                    <Field data-invalid={!!e?.buffer_after}>
                      <FieldLabel htmlFor={`${id}-after`}>
                        Buffer after<span className="sr-only"> (minutes)</span>
                      </FieldLabel>
                      <MinutesInput
                        id={`${id}-after`}
                        aria-invalid={!!e?.buffer_after}
                        aria-describedby={describe("buffer_after")}
                        {...register(`types.${index}.buffer_after`)}
                      />
                      <FieldError id={`${id}-buffer_after-error`}>{e?.buffer_after?.message}</FieldError>
                    </Field>
                    {/* Remove sits beside the calendar, lined up with the box; the calendar's error goes under both. */}
                    <div className="flex items-end gap-2 @min-[18.5rem]/type:col-span-3">
                      <Field data-invalid={!!e?.calendar_id} className="min-w-0 flex-1">
                        <FieldLabel htmlFor={`${id}-calendar`}>Books into</FieldLabel>
                        <NativeSelect
                          id={`${id}-calendar`}
                          aria-invalid={!!e?.calendar_id}
                          aria-describedby={describe("calendar_id")}
                          {...register(`types.${index}.calendar_id`)}
                        >
                          <option value="">No calendar yet</option>
                          {calendars.map((c) => (
                            <option key={c.id} value={String(c.id)}>
                              {c.label} ({ownerLine(c)})
                            </option>
                          ))}
                        </NativeSelect>
                      </Field>
                      <Button type="button" variant="ghost" onClick={() => remove(index)} aria-label={`Remove ${name}`}>
                        <Trash2Icon data-icon="inline-start" aria-hidden="true" />
                        Remove
                      </Button>
                    </div>
                    <FieldError id={`${id}-calendar_id-error`} className="-mt-1 @min-[18.5rem]/type:col-span-3">
                      {e?.calendar_id?.message}
                    </FieldError>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        <FieldError>{listError}</FieldError>
        <Button
          type="button"
          variant="outline"
          disabled={atLimit}
          onClick={() => append(newType(calendars), { shouldFocus: true, focusName: `types.${fields.length}.name` })}
        >
          <PlusIcon data-icon="inline-start" aria-hidden="true" />
          Add appointment type
        </Button>
        {atLimit && <p className="text-sm text-muted-foreground">Up to {MAX_TYPES} appointment types.</p>}
      </div>
    </Section>
  );
}

function HoursSection({ form, timeZone }: { form: UseFormReturn<Values>; timeZone: string }) {
  return (
    <Section
      id="bookable-hours"
      title="Bookable hours"
      info="When appointments can start and end."
      description={`Times are in ${timeZone.replaceAll("_", " ")}, the organisation's time zone.`}
    >
      {/* The day names share one column, as wide as the longest. */}
      <ul aria-label="Bookable hours by day" className="grid divide-y sm:grid-cols-[auto_minmax(0,1fr)] sm:gap-x-3">
        {WEEKDAYS.map(([day, label]) => (
          <DayRow key={day} form={form} day={day} label={label} />
        ))}
      </ul>
    </Section>
  );
}

function DayRow({ form, day, label }: { form: UseFormReturn<Values>; day: Weekday; label: string }) {
  const { fields, append, remove } = useFieldArray({ control: form.control, name: `hours.${day}` });
  const dayErrors = form.formState.errors.hours?.[day];
  const errorId = useId();
  const messages = fields.map((_f, i) => dayErrors?.[i]?.to?.message).filter(Boolean);
  return (
    <li className="grid items-center gap-2 py-2 first:pt-0 last:pb-0 sm:col-span-2 sm:grid-cols-subgrid sm:gap-x-3">
      <span className="text-sm font-medium">{label}</span>
      {/* One line per day: its periods, or "Not bookable", then the button to add one. */}
      <div className="flex flex-wrap items-center gap-2">
        {fields.length === 0 && <p className="mr-1 text-sm text-muted-foreground">Not bookable</p>}
        {fields.map((field, i) => {
          const invalid = !!dayErrors?.[i]?.to;
          return (
            <div key={field.id} className="flex flex-wrap items-center gap-1.5">
              <Input
                type="time"
                aria-label={`${label} period ${i + 1} from`}
                className="w-28 tabular-nums"
                aria-invalid={invalid}
                aria-describedby={invalid ? errorId : undefined}
                {...form.register(`hours.${day}.${i}.from`)}
              />
              <span aria-hidden="true" className="text-muted-foreground">
                –
              </span>
              <Input
                type="time"
                aria-label={`${label} period ${i + 1} to`}
                className="w-28 tabular-nums"
                aria-invalid={invalid}
                aria-describedby={invalid ? errorId : undefined}
                {...form.register(`hours.${day}.${i}.to`)}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="size-11 sm:size-8"
                aria-label={`Remove ${label} period ${i + 1}`}
                onClick={() => remove(i)}
              >
                <XIcon aria-hidden="true" />
              </Button>
            </div>
          );
        })}
        {fields.length < MAX_PERIODS &&
          // A day with hours gets a + beside its last ×, so the day stays on one line in a narrow column. On a phone it
          // wraps under the times anyway, so there it stays a short text link.
          (fields.length ? (
            <Button
              type="button"
              variant="link"
              size="sm"
              className="h-auto px-0 sm:size-8 sm:rounded-md sm:hover:bg-muted sm:hover:no-underline"
              aria-label={`Add a period on ${label}`}
              onClick={() => {
                const last = form.getValues(`hours.${day}.${fields.length - 1}.to`);
                append(last && last < "17:00" ? { from: last, to: "17:00" } : { from: "09:00", to: "17:00" });
              }}
            >
              <PlusIcon aria-hidden="true" className="size-3.5 sm:size-4" />
              <span className="sm:sr-only">Add another period</span>
            </Button>
          ) : (
            <Button
              type="button"
              variant="link"
              size="sm"
              className="h-auto px-0"
              aria-label={`Add a period on ${label}`}
              onClick={() => append({ from: "09:00", to: "17:00" })}
            >
              <PlusIcon data-icon="inline-start" aria-hidden="true" />
              Add hours
            </Button>
          ))}
        {messages.length > 0 && (
          <p id={errorId} className="basis-full text-sm text-destructive">
            {messages[0]}
          </p>
        )}
      </div>
    </li>
  );
}

/** A booking rule on one line: its name, then its box; a range or an error sits under the box. */
const RULE = "grid gap-2 sm:grid-cols-[minmax(0,14rem)_10rem] sm:items-center sm:gap-x-4 sm:gap-y-1.5";

/** A number of minutes. The unit sits inside the box so the label stays short; screen readers hear it in the label. */
function MinutesInput({ className, ...props }: ComponentProps<typeof Input>) {
  return (
    <div className="relative">
      <Input inputMode="numeric" className={`pr-10 tabular-nums ${className ?? ""}`} {...props} />
      <span
        aria-hidden="true"
        className="pointer-events-none absolute inset-y-0 right-2.5 flex items-center text-sm text-muted-foreground"
      >
        min
      </span>
    </div>
  );
}

function RulesSection({ form }: { form: UseFormReturn<Values> }) {
  const { register } = form;
  const { errors } = form.formState;
  const savedNotice = Number(form.formState.defaultValues?.min_notice_minutes ?? 0);
  const notices = NOTICE_CHOICES.some(([n]) => n === savedNotice)
    ? NOTICE_CHOICES
    : [...NOTICE_CHOICES, [savedNotice, `${savedNotice} minutes`] as [number, string]].sort((a, b) => a[0] - b[0]);
  return (
    <Section id="booking-rules" title="Booking rules" info="How far ahead callers can book, and how soon.">
      <FieldGroup>
        <Field data-invalid={!!errors.days_ahead} className={RULE}>
          <FieldLabel htmlFor="booking-days-ahead">
            How far ahead (days)
          </FieldLabel>
          <Input
            id="booking-days-ahead"
            inputMode="numeric"
            className="tabular-nums"
            aria-invalid={!!errors.days_ahead}
            aria-describedby={`booking-days-ahead-help${errors.days_ahead ? " booking-days-ahead-error" : ""}`}
            {...register("days_ahead")}
          />
          <FieldDescription id="booking-days-ahead-help" className="sm:col-start-2">
            From 1 to 365.
          </FieldDescription>
          <FieldError id="booking-days-ahead-error" className="sm:col-start-2">{errors.days_ahead?.message}</FieldError>
        </Field>
        <Field data-invalid={!!errors.min_notice_minutes} className={RULE}>
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor="booking-min-notice">Minimum notice</FieldLabel>
            <InfoTip label="Minimum notice" id="booking-min-notice-help">
              The soonest a caller can book from now.
            </InfoTip>
          </div>
          <NativeSelect
            id="booking-min-notice"
            aria-invalid={!!errors.min_notice_minutes}
            aria-describedby="booking-min-notice-help"
            {...register("min_notice_minutes")}
          >
            {notices.map(([value, label]) => (
              <option key={value} value={String(value)}>
                {label}
              </option>
            ))}
          </NativeSelect>
          <FieldError className="sm:col-start-2">{errors.min_notice_minutes?.message}</FieldError>
        </Field>
        <Field data-invalid={!!errors.slot_step_minutes} className={RULE}>
          <div className="flex items-center gap-1">
            <FieldLabel htmlFor="booking-slot-step">Start times every</FieldLabel>
            <InfoTip label="Start times every" id="booking-slot-step-help">
              Such as 10:00, 10:30, 11:00.
            </InfoTip>
          </div>
          <NativeSelect
            id="booking-slot-step"
            aria-invalid={!!errors.slot_step_minutes}
            aria-describedby="booking-slot-step-help"
            {...register("slot_step_minutes")}
          >
            <option value="15">15 minutes</option>
            <option value="30">30 minutes</option>
            <option value="60">Hour</option>
          </NativeSelect>
          <FieldError className="sm:col-start-2">{errors.slot_step_minutes?.message}</FieldError>
        </Field>
      </FieldGroup>
    </Section>
  );
}
